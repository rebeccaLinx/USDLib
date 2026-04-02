import os
import re
import copy
import uuid
import hashlib
import logging
from pxr import Sdf, Usd, UsdGeom, UsdShade

from avalon import io

from ms.usd import util as usd_utils

from reveries.common import get_fps
from reveries.common import utils
from reveries.common import path_resolver
# from reveries.common.usd import utils as usd_utils

log = logging.getLogger(__name__)
log.setLevel(logging.DEBUG)

PRIM_FILE_NAME = 'posPrim.usda'
NOASSET_PRIM_FILE_NAME = 'posPrim_noAsset.usda'
SRC_FILE_NAME = 'src_tmp.usd'
DATA_POS_NAME = '.usd'


class PositionDataExport(object):
    def __init__(
            self, export_node, output_dir=None, frame_range=[]
    ):
        if not isinstance(export_node, list):
            export_node = [export_node]
        self.export_node = export_node
        self.frame_range = frame_range
        self.output_dir = output_dir or self._get_output_dir()

        self.del_prims = ['NurbsCurves']
        self.del_attrs = [
            'doubleSided', 'extent', 'faceVertexCounts', 'faceVertexIndices',
            'normals', 'points', 'subdivisionScheme'
        ]

    def _get_output_dir(self):
        _dir = io.mapped_paths(r'C:/temp/usd_test_{}'.format(
            str(uuid.uuid4()).replace('-', '')[:5]))

        if not os.path.exists(_dir):
            os.makedirs(_dir)
            os.chmod(_dir, 777)
        return _dir

    def _get_object_id(self, node):
        hasher = hashlib.sha1()
        hasher.update(node.encode('utf-8'))
        _uuid = hasher.hexdigest()
        return _uuid[:4]

    def _get_file_name(self, node):
        from reveries.maya import lib

        ns = lib.get_ns(node)
        if ns not in [':']:
            file_name = ns.split(':')[-1]
        else:
            file_name = node.split('|')[-1]
        return '{}_{}'.format(file_name, self._get_object_id(node))

    @classmethod
    def get_children_from_setdress(cls, in_node, sub_models=[], sub_sets=[]):
        import maya.cmds as cmds

        set_members = cmds.sets(in_node, query=True)
        for _m in set_members:
            if not cmds.attributeQuery('loader', node=_m, exists=True):
                continue
            _m_loader = cmds.getAttr('{}.loader'.format(_m))

            if _m_loader not in ['SetDressLoader', 'ModelLoader']:
                continue

            if _m_loader in ['SetDressLoader']:
                _set_group = cmds.listConnections(_m + ".subsetGroup")[0]
                sub_sets.append(_set_group)
                cls.get_children_from_setdress(
                    _m, sub_models=sub_models, sub_sets=sub_sets)

            elif _m_loader in ['ModelLoader']:
                _mod_group = cmds.listConnections(_m + ".subsetGroup")[0]
                sub_models.append(_mod_group)

        return sub_models, sub_sets

    def export(self):
        import maya.cmds as cmds
        from reveries.maya import pipeline
        from reveries.maya.usd import load_maya_plugin

        load_maya_plugin()
        all_export_node = copy.deepcopy(self.export_node)

        for _node_from_input in self.export_node:
            container = pipeline.get_container_from_group(_node_from_input)
            if not container:
                continue

            if cmds.getAttr('{}.loader'.format(container)) in ['SetDressLoader']:
                _sub_models, _ = self.get_children_from_setdress(
                    container, sub_models=[], sub_sets=[]
                )
                all_export_node.remove(_node_from_input)
                all_export_node.extend(_sub_models)

        all_export_node = list(set(all_export_node))
        for _mod_top in all_export_node:
            _node, _type = self._get_export_node(_mod_top)
            if _type in ['mayaUsdProxyShape']:
                self._export_from_usd(_node)
            else:
                self._export(_node)

    def _get_export_node(self, node):
        import maya.cmds as cmds

        node_type = 'transform'
        export_node = cmds.ls(node, long=True)[0]

        if not cmds.referenceQuery(export_node, isNodeReferenced=True):
            root_grp = cmds.listRelatives(export_node)[0]
            export_node = cmds.listRelatives(root_grp, fullPath=True)[0]
            node_type = cmds.objectType(export_node)
        elif export_node.endswith('ROOT'):
            export_node = cmds.listRelatives(export_node, fullPath=True)[0]
            node_type = cmds.objectType(export_node)

        return export_node, node_type

    def _copy_stage(self, file_path):
        src_stage = usd_utils.open_stage(file_path)
        new_layer = Sdf.Layer.CreateAnonymous()
        new_layer.TransferContent(src_stage.GetRootLayer())
        stage = Usd.Stage.Open(new_layer)

        return stage

    def _add_asset_info(self, root_prim, export_node):
        import maya.cmds as cmds
        from reveries.maya import lib, pipeline
        from reveries.common import get_publish_files

        node = export_node.split('|')[-1]
        ns = lib.get_ns(node)
        if ns in [':']:
            container = pipeline.get_container_from_group(node)
        else:
            container = pipeline.get_container_from_namespace(ns)
        asset_id = cmds.getAttr('{}.assetId'.format(container))
        subset_id = cmds.getAttr("{}.subsetId".format(container))

        root_prim.SetAssetInfoByKey('asset_id', asset_id)
        root_prim.SetAssetInfoByKey('subset_id', subset_id)

        return asset_id, subset_id

    def _update_hierarchy(self, export_node, stage):
        layer = stage.GetRootLayer()
        destination_path = '/ROOT/MOD'
        components = export_node.lstrip('|').split('|')
        export_prim_path = '/' + '/'.join(
            re.sub(r'.*?:', '', comp) for comp in components)

        root_usd_path, _ = export_prim_path.rsplit('/', 1)  # '/modelDefault/ROOT'
        top_root = root_usd_path.split('/')[1]

        temp_layer = Sdf.Layer.CreateAnonymous()
        Sdf.CopySpec(layer, root_usd_path, temp_layer, '/temp')
        stage.RemovePrim(root_usd_path)
        UsdGeom.Xform.Define(stage, destination_path)
        Sdf.CopySpec(temp_layer, '/temp', layer, destination_path)
        temp_layer.Clear()

        if top_root != 'ROOT':
            stage.RemovePrim('/{}'.format(top_root))

        return stage

    def _export(self, export_node):
        import maya.cmds as cmds
        from reveries.maya import lib
        from reveries.maya.usd.maya_export import MayaUsdExporter

        output_path = r'{}/{}{}'.format(
            self.output_dir, self._get_file_name(export_node), DATA_POS_NAME)

        # Export src file
        src_path = r'{}/{}'.format(self.output_dir, SRC_FILE_NAME)
        cmds.select(export_node)
        exporter = MayaUsdExporter(
            node=export_node,
            export_path=src_path,
            frame_range=self.frame_range, export_selected=True
        )
        exporter.mergeTransformAndShape = True
        exporter.animation = True
        exporter.export(force=True)
        cmds.select(cl=True)

        stage = self._copy_stage(src_path)
        stage = self._update_hierarchy(export_node, stage)

        delete_prims = []
        for prim in stage.TraverseAll():
            if prim.GetTypeName() in self.del_prims:
                delete_prims.append(prim.GetPath())

            if prim.GetTypeName() in ['Mesh']:
                for attr in self.del_attrs:
                    prim.RemoveProperty(attr)

        if delete_prims:
            for _prim in delete_prims:
                stage.RemovePrim(_prim)

        # Add metadata
        root_prim = stage.GetPrimAtPath('/ROOT')
        UsdGeom.Xform.Define(stage, '/ROOT')
        stage.SetDefaultPrim(root_prim)

        stage.SetFramesPerSecond(get_fps())
        stage.SetTimeCodesPerSecond(get_fps())

        # Add asset info
        asset_id, subset_id = self._add_asset_info(root_prim, export_node)

        # Set kind
        asset_type = utils.get_asset_type(asset_id=asset_id)
        if asset_type:
            root_prim.SetMetadata("kind", asset_type)
        else:
            root_prim.SetMetadata("kind", 'component')

        # print(stage.GetRootLayer().ExportToString())
        stage.GetRootLayer().Export(output_path)
        log.info('Export data file: {}'.format(output_path))

    def _export_from_usd(self, export_node):
        import mayaUsd
        import maya.cmds as cmds

        src_path = r'{}/{}'.format(self.output_dir, SRC_FILE_NAME)
        output_path = r'{}/{}{}'.format(
            self.output_dir, self._get_file_name(export_node), DATA_POS_NAME)

        maya_stage = mayaUsd.ufe.getStage(export_node)
        maya_stage.GetRootLayer().Export(src_path)

        stage = self._copy_stage(src_path)
        root_prim = stage.GetPrimAtPath('/ROOT')

        # Get reference path
        prim_spec = stage.GetRootLayer().GetPrimAtPath('/ROOT')
        references = prim_spec.referenceList
        ref = references.GetAddedOrExplicitItems()[0]

        # Remove reference
        references = root_prim.GetReferences()
        references.ClearReferences()

        # Add metadata
        UsdGeom.Xform.Define(stage, '/ROOT')
        stage.SetDefaultPrim(root_prim)

        stage.SetFramesPerSecond(get_fps())
        stage.SetTimeCodesPerSecond(get_fps())

        # Add assetInfo
        root_prim.SetAssetInfoByKey('ref_in_maya', ref.assetPath)

        proxy_tram = cmds.listRelatives(export_node, parent=True, fullPath=True)
        top_grp = cmds.listRelatives(proxy_tram[0], parent=True, fullPath=True)
        asset_id, subset_id = self._add_asset_info(root_prim, top_grp[0])

        # Set kind
        asset_type = utils.get_asset_type(asset_id=asset_id)
        if asset_type:
            root_prim.SetMetadata("kind", asset_type)
        else:
            root_prim.SetMetadata("kind", 'component')

        # stage.Export(output_path)
        stage.GetRootLayer().Export(output_path)
        log.info('Export data file: {}'.format(output_path))


class PositionPrimExport(object):
    def __init__(self, output_dir):

        self.out_dir = output_dir
        self.out_path = r'{}/{}'.format(output_dir, PRIM_FILE_NAME)
        self.no_asset_out_path = r'{}/{}'.format(output_dir, NOASSET_PRIM_FILE_NAME)

        self.path_resolver = path_resolver.PathResolver()

        self.file_data = {}
        self._get_file_data()

    def _get_file_data(self):

        for f in os.listdir(self.out_dir):
            if SRC_FILE_NAME in f:
                continue

            file_path = r'{}/{}'.format(self.out_dir, f)

            stage = usd_utils.open_stage(file_path)
            prim = stage.GetPrimAtPath('/ROOT')

            # Retrieve the 'assetInfo' metadata
            asset_info = prim.GetMetadata("assetInfo")

            # Check if 'assetInfo' exists and print it
            if not asset_info:
                continue

            _subset_data = {}

            if 'ref_in_maya' in asset_info:
                path_in_maya = asset_info['ref_in_maya']
                self.path_resolver.analysis_path(path_in_maya)
                parent_path = self.path_resolver.get_latest_file(key='latestFileName')
            else:
                parent_path = usd_utils.get_asset_usd(asset_id=asset_info['asset_id'])
                subset = io.find_one({'_id': io.ObjectId(asset_info['subset_id'])})

                if subset['data'].get('lod', {}).get('info'):
                    _data = subset['data'].get('lod', {}).get('info')
                    _subset_data = {
                        'model_variant': _data.split(':')[0],
                        'lod_variant': _data.split(':')[1]
                    }
                else:
                    _subset_data = {'model_variant': subset['name']}

            _key = f.split('.')[0]
            self.file_data.setdefault(_key, dict()).update({
                'asset': parent_path,
                'data': './{}'.format(f),
                'subset_data': _subset_data
            })

        # from pprint import pprint
        # pprint(self.file_data)

    def export(self):
        self._export_prim()
        self._export_no_asset_prim()

    def _export_prim(self):
        """
        Export position prim usd file
        :param out_path: (str) out put file path
        :param p_data: (dict) position data. eg:
            {
                'Princess_Byzantine_geo_GP': {
                    'asset': './geom.usd',
                    'data': './position_data.usda'.
                    'subset_data': {
                        'model_variant': 'modelBrokenH',
                        'lod_variant': 'low'
                    }
                }
            }
        :return: None
        """

        stage = Usd.Stage.CreateInMemory()

        env_prim_path = r'/ROOT/Environment'
        UsdGeom.Xform.Define(stage, env_prim_path)
        env_prim = stage.GetPrimAtPath(env_prim_path)

        for _name, _data in self.file_data.items():
            _prim_path = r'{}/{}'.format(env_prim_path, _name)
            _define = UsdGeom.Xform.Define(stage, _prim_path)
            _prim = stage.GetPrimAtPath(_prim_path)

            _prim.GetReferences().SetReferences([
                Sdf.Reference(_data['data'])
            ])
            _prim.GetReferences().AddReference(
                assetPath=_data['asset'],
                primPath="/ROOT"
            )

            if 'model_variant' in _data['subset_data']:
                mv = _prim.GetVariantSet('modelVariant')
                mv.SetVariantSelection(_data['subset_data']['model_variant'])

                if _data['subset_data'].get('lod_variant'):
                    lod = _prim.GetVariantSet('switchLOD')
                    lod.SetVariantSelection(_data['subset_data']['lod_variant'])

        # Set default prim
        UsdGeom.Xform.Define(stage, "/ROOT")
        root_prim = stage.GetPrimAtPath('/ROOT')
        stage.SetDefaultPrim(root_prim)
        stage.SetFramesPerSecond(get_fps())
        stage.SetTimeCodesPerSecond(get_fps())

        # Set kind
        env_prim.SetMetadata('kind', 'environment')
        root_prim.SetMetadata('kind', 'assembly')

        # print(stage.GetRootLayer().ExportToString())
        stage.GetRootLayer().Export(self.out_path)

    def _export_no_asset_prim(self):
        stage = Usd.Stage.CreateInMemory()

        env_prim_path = r'/ROOT/Environment'
        UsdGeom.Xform.Define(stage, env_prim_path)
        env_prim = stage.GetPrimAtPath(env_prim_path)

        for _name, _data in self.file_data.items():
            _prim_path = r'{}/{}'.format(env_prim_path, _name)
            _define = UsdGeom.Xform.Define(stage, _prim_path)
            _prim = stage.GetPrimAtPath(_prim_path)

            _prim.GetReferences().SetReferences([Sdf.Reference(_data['data'])])

        # Set default prim
        UsdGeom.Xform.Define(stage, "/ROOT")
        root_prim = stage.GetPrimAtPath('/ROOT')
        stage.SetDefaultPrim(root_prim)
        stage.SetFramesPerSecond(get_fps())
        stage.SetTimeCodesPerSecond(get_fps())

        # Set kind
        env_prim.SetMetadata('kind', 'environment')
        root_prim.SetMetadata('kind', 'assembly')

        # print(stage.GetRootLayer().ExportToString())
        stage.GetRootLayer().Export(self.no_asset_out_path)


def export(export_node, output_dir=None, frame_range=[]):
    """

    :param export_node: (str)/(list) export node name (stm has namespace)
    :param output_dir:
    :param frame_range:
    :return:
    """
    exporter = PositionDataExport(
        export_node,
        output_dir=output_dir,
        frame_range=frame_range
    )
    exporter.export()

    prim_exporter = PositionPrimExport(
        output_dir=output_dir
    )
    prim_exporter.export()
