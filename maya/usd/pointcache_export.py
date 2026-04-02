# -*- coding: utf-8 -*-
import os
import uuid
import copy
import json
import shutil
import re
import logging

from avalon import io
from pxr import Usd, UsdGeom, Sdf, Vt

from ms.usd.util import get_asset_usd

from reveries import common as utils
from reveries.common import get_publish_files
from reveries.common.usd import utils as usd_utils
from reveries.maya.usd import ctrl_export

SOURCE_NAME = 'source.usd'
DATA_NAME = 'authored_data_{file_uuid}.usd'
PRIM_NAME = 'pc_prim_{file_uuid}.usda'
OVER_ACTIVE = 'over_active_{file_uuid}.usda'
CTL_NAME = ctrl_export.CTL_FILE
CTL_GRP_NAME = ctrl_export.CTL_GRP_NAME
MESH_OVER_VIS_NAME = 'over_mesh_vis.usda'

log = logging.getLogger('USDCacheExporter')


class PointCacheExtractor(object):
    """
    Export point cache only.
    """
    def __init__(
            self,
            source_path=None, shot_time=None, root_usd_path=None,
            has_proxy=None, **kwargs
    ):
        self.source_path = source_path
        self.shot_time = shot_time

        self.source_stage = None
        self.override_stage = None
        self.root_usd_path = root_usd_path
        # '/rigDefault/ROOT/Group/Geometry/modelDefault/ROOT'
        self.has_proxy = has_proxy

        self.del_prims = [
            'Material', 'Scope',
            # 'NurbsCurves','GeomSubset',
        ]
        self.del_attrs = [
            # 'extent',
            'material:binding',
            'doubleSided',
            'faceVertexCounts', 'faceVertexIndices',
            # 'normals',
            # 'points',
            # 'skel:animationSource',  # commit it to fix joint size
            'indices', 'elementType', 'familyName',
            'primvars:SculptFreezeColorTemp',
            'primvars:SculptFreezeColorTemp:indices',
            'primvars:SculptMaskColorTemp',
            'primvars:SculptMaskColorTemp:indices',
            'blendShapeWeights'
        ]

    def _create_stage(self):
        self.override_stage = Usd.Stage.CreateInMemory()
        if self.shot_time:
            self.override_stage.SetStartTimeCode(self.shot_time[0])
            self.override_stage.SetEndTimeCode(self.shot_time[1])

    def _set_vis_value(self, mesh, over_mesh):
        vis = mesh.GetVisibilityAttr()

        if vis.GetTimeSamples():
            over_vis = over_mesh.CreateVisibilityAttr()

            for time_sample in vis.GetTimeSamples():
                over_vis.Set(
                    vis.Get(time_sample),
                    time=Usd.TimeCode(time_sample)
                )
        else:
            source_value = vis.Get()

            if source_value == "invisible":
                over_vis = over_mesh.CreateVisibilityAttr()
                over_vis.Set(source_value)

    def _reset_model_hierarchy(self):
        src_stage = usd_utils.open_stage(self.source_path)
        # src_layer = Sdf.Layer.FindOrOpen(self.source_path)
        new_layer = Sdf.Layer.CreateAnonymous()
        new_layer.TransferContent(src_stage.GetRootLayer())
        stage = Usd.Stage.Open(new_layer)

        # Remove parent primitive
        layer = stage.GetRootLayer()
        default_prim_name = layer.defaultPrim
        if ':' in default_prim_name:
            default_prim_name = default_prim_name.split(':')[-1]

        if default_prim_name != "ROOT":
            destination_path = '/ROOT'

            temp_layer = Sdf.Layer.CreateAnonymous()
            Sdf.CopySpec(layer, self.root_usd_path, temp_layer, '/temp')
            stage.RemovePrim(self.root_usd_path)
            UsdGeom.Xform.Define(stage, destination_path)
            Sdf.CopySpec(temp_layer, '/temp', layer, destination_path)
            temp_layer.Clear()

        try:
            del_prim = "/{}".format(self.root_usd_path.split("/")[1])
            stage.RemovePrim(del_prim)
        except Exception as e:
            log.warning(e)

        reset_model_grp = []
        for prim in stage.TraverseAll():
            prim_path = str(prim.GetPath())
            # if re.search(r"Geometry.*ROOT$", prim_path):
            if re.search(r"ROOT$", prim_path):
                reset_model_grp.append(prim_path)

        for _model_path in reset_model_grp:
            destination_path = r'{}/MOD'.format(_model_path)
            source_layer = stage.GetRootLayer()

            temp_layer = Sdf.Layer.CreateAnonymous()
            Sdf.CopySpec(source_layer, _model_path, temp_layer, '/temp')
            stage.RemovePrim(_model_path)
            UsdGeom.Xform.Define(stage, destination_path)
            Sdf.CopySpec(temp_layer, '/temp', source_layer, destination_path)
            temp_layer.Clear()

        # !! Important - Set the stage to None to release the file handle
        src_stage = None

        return stage

    def _process(self, save_path):
        from reveries.common import get_fps
        from reveries.common.usd.utils import get_UpAxis

        self._create_stage()

        # Update source stage
        export_stage = self._reset_model_hierarchy()

        delete_prims = []
        for prim in export_stage.TraverseAll():
            # if prim.GetTypeName() in self.skip_prims:
            #     continue

            if prim.GetTypeName() in self.del_prims:
                delete_prims.append(prim.GetPath())

            for attr in self.del_attrs:
                prim.RemoveProperty(attr)

            if prim.GetTypeName() in ['Mesh']:
                prim.SetSpecifier(Sdf.SpecifierOver)
                prim.SetTypeName('')
        
        if export_stage.GetPrimAtPath('/usd_ctl_grp'):
            delete_prims.append('/usd_ctl_grp')

        if delete_prims:
            for _prim in delete_prims:
                export_stage.RemovePrim(_prim)

        # Reset root vis value
        self._reset_vis_value(export_stage)

        # Set fps and axis
        export_stage.SetFramesPerSecond(get_fps())
        export_stage.SetTimeCodesPerSecond(get_fps())
        UsdGeom.SetStageUpAxis(export_stage, get_UpAxis(host="Maya"))

        export_stage.Export(save_path)

    def _reset_vis_value(self, export_stage):
        bk_stage = usd_utils.open_stage(self.source_path)

        for _info in [(1, '/ROOT/MOD'), (2, '/ROOT')]:
            root_p_path = self.root_usd_path.rsplit('/', _info[0])[0]
            root_p_prim = bk_stage.GetPrimAtPath(root_p_path)

            src_xform = UsdGeom.Xform(root_p_prim)
            export_prim = export_stage.GetPrimAtPath(_info[1])
            export_xform = UsdGeom.Xform(export_prim)
            self._set_vis_value(src_xform, export_xform)

    def get_stage(self):
        return self.override_stage

    def export(self, save_path):
        self._process(save_path)

    def clean(self):
        os.remove(self.source_path)


class PointCacheExporter(object):
    def __init__(
            self,
            output_dir=None, export_node=None, frame_range=[],
            asset_name=None, out_cache=None, look_variant=None,
            export_ctl=False, **kwargs
    ):

        import maya.cmds as cmds
        from reveries.maya.usd import get_export_hierarchy

        if not frame_range:
            self.start_frame = cmds.playbackOptions(query=True, ast=True)
            self.end_frame = cmds.playbackOptions(query=True, aet=True)
        else:
            self.start_frame, self.end_frame = frame_range

        self.export_node = export_node
        self.staging_dir = output_dir
        self.asset_name = asset_name
        self.look_variant = look_variant
        self.model_data = {}
        self.export_ctl = export_ctl
        self.default_prim = None
        
        self.merge_uuid = str(uuid.uuid4()).replace('-', '')[:5]
        self.merge_file_name = kwargs.get('file_name') or \
            PRIM_NAME.format(file_uuid=self.merge_uuid)

        self.frame_step = kwargs.get('frame_step', 1.0)
        self.frame_sample = kwargs.get('frame_sample', 0.0)

        self.cfx = kwargs.get('cfx', False)
        if out_cache:
            self.out_cache = []
            for _cache in out_cache:
                self.out_cache.append(cmds.ls(_cache, long=True)[0])
            # self.out_cache = out_cache
        else:
            self.out_cache = cmds.listRelatives(
                export_node, allDescendents=True, fullPath=True, type='mesh')

        self.rig_ns = self.export_node.split('|')[-1].split(":")[0]

    def _set_vis_value(self, mesh, over_mesh):
        vis = mesh.GetVisibilityAttr()
        if vis.GetTimeSamples():
            over_vis = over_mesh.CreateVisibilityAttr()

            for time_sample in vis.GetTimeSamples():
                over_vis.Set(
                    vis.Get(time_sample),
                    time=Usd.TimeCode(time_sample)
                )
        else:
            source_value = vis.Get()

            if source_value == "invisible":
                over_vis = over_mesh.CreateVisibilityAttr()
                over_vis.Set(source_value)

    def _check_id_exists(self, _id, grp_name, id_type):
        _filter = {
            "_id": io.ObjectId(_id)
        }
        _data = io.find_one(_filter)
        if _data:
            return _id
        else:
            self._set_log("{}: {} not exist in publish.".format(grp_name, id_type))
            return None

    def _get_asset_prim_file(self, grp_name, asset_id):
        asset_prim_file = get_asset_usd(asset_id=asset_id)

        if not asset_prim_file:
            self._set_log("{}: Missing asset_prim.usd file.".format(grp_name))

        return asset_prim_file

    def _get_model_subset_data(self):
        import maya.cmds as cmds
        from reveries.maya import utils as maya_utils
        from reveries.maya import pipeline

        rig_container = pipeline.get_container_from_namespace(self.rig_ns)
        rig_subset_id = cmds.getAttr("{}.subsetId".format(rig_container))
        rig_subset = io.find_one({'_id': io.ObjectId(rig_subset_id)})
        rig_usd = io.find_one({
            'parent': rig_subset['parent'],
            'name': '{}Prim'.format(rig_subset['name'])
        })
        if not rig_usd:
            log.error('Not found rig usd for {}'.format(rig_subset['name']))
            return

        model_subset_json = get_publish_files.get_files(
            rig_usd["_id"], key='modelDataFileName').get("USD", "")

        with open(model_subset_json, "r") as file:
            _model_data = json.load(file)
        all_model_data = _model_data.get('model_data', {})

        model_group, _ = maya_utils.get_model_reference_group(self.export_node)

        for _group in model_group:
            children = cmds.listRelatives(
                _group, allDescendents=True, type="transform", fullPath=True)

            for _child in reversed(children):
                if not _child.endswith("ROOT"):
                    continue

                parent_grp = cmds.listRelatives(_child, parent=True)[0]
                maya_long_path = cmds.ls(_child, long=True)[0]

                # full_ns = _child.rsplit(':', 1)[0]
                # prim_path = maya_long_path.replace('|', '/').replace("{}:".format(full_ns), '')
                # prim_path = prim_path.replace("{}:".format(self.rig_ns), '')

                if self.cfx and self.out_cache:
                    all_mod = cmds.listRelatives(_child, allDescendents=True, fullPath=True)
                    for _oc in self.out_cache:
                        if _oc in all_mod:
                            break
                    else:
                        continue

                components = maya_long_path.lstrip('|').split('|')
                prim_path = '/' + '/'.join(
                    re.sub(r'.*?:', '', comp) for comp in components)
                maya_short_path = '|' + '|'.join(re.sub(r'.*?:', '', comp) for comp in components)

                # prim_path = '/rigDefault/ROOT/Group/Geometry/modelDefault/ROOT'

                mod_key = parent_grp.replace("{}:".format(self.rig_ns), '')
                if mod_key not in all_model_data.keys():
                    continue
                child_mod_data = all_model_data[mod_key]
                mod_subset = io.find_one({'_id': io.ObjectId(child_mod_data['subset_id'])})
                mod_prim_usd = io.find_one({
                    'parent': mod_subset['parent'],
                    'name': '{}Prim'.format(mod_subset['name'])
                })
                if not mod_prim_usd:
                    continue
                mod_lod_info = mod_subset['data'].get('lod', {}).get('info', mod_subset['name'])

                _grp_short_name = cmds.ls(_group, long=False)[0]
                self.model_data.setdefault(_grp_short_name, dict())

                asset_prim_file = self._get_asset_prim_file(_grp_short_name, child_mod_data['asset_id'])
                self.model_data[_grp_short_name]["asset_prim_file"] = asset_prim_file
                self.model_data[_grp_short_name]["mod_info"] = mod_lod_info

                self.model_data[_grp_short_name]["maya_long_path"] = maya_long_path
                self.model_data[_grp_short_name]["maya_short_path"] = maya_short_path
                self.model_data[_grp_short_name]["usd_prim_path"] = prim_path

                if not self.default_prim:
                    self.default_prim = prim_path.split('/')[1]

        # from pprint import pprint
        # pprint(self.model_data)

    def export_usd(self):
        from reveries.maya.usd import load_maya_plugin
        load_maya_plugin()

        log.info(
            'start frame: %s\n'
            'end frame: %s' % (self.start_frame, self.end_frame)
        )

        self._get_model_subset_data()

        # === Export source.usd === #
        self.source_outpath = r'{}/{}'.format(self.staging_dir, SOURCE_NAME)
        self._export_source(self.source_outpath)

        # === Export cache item === #
        self.top_grp = ''
        for _mod_grp, _mod_data in self.model_data.items():
            file_uuid = str(uuid.uuid4()).replace('-', '')[:5]
            _usd_mod_grp = _mod_grp.replace('{}:'.format(self.rig_ns), '').replace(':', '_')

            # === Export authored_data.usda === #
            data_file_name = DATA_NAME.format(file_uuid=file_uuid)
            outpath = r'{}/{}/{}'.format(
                self.staging_dir, _usd_mod_grp, 
                data_file_name
            )
            self._export_authored_data(outpath, _mod_data['usd_prim_path'])
            log.info('{} authored_data.usd done'.format(_mod_grp))

            # === Export ani.usda === #
            outpath = r'{}/{}/{}'.format(
                self.staging_dir, _usd_mod_grp, 
                PRIM_NAME.format(file_uuid=file_uuid)
            )
            self._export_prim(outpath, _mod_data, data_file_name)
            if os.path.exists(outpath):
                log.info('{} pointcache_prim.usda done.\n'.format(_mod_grp))

            self.top_grp = _mod_data['usd_prim_path']
        
        # === Export controller === #
        if self.export_ctl:
            self._export_ctl(self.staging_dir)
            log.info('ctrl.usd done')

        # === Export merge usd === #
        self._export_merge()
        self.export_override_active()

        log.info("Pointcache USD done.")

    def _export_ctl(self, output_dir):
        ctrl_export.CtrlDataExporter.split_ctl_data(
            self.source_outpath, output_dir, 
            start_frame=self.start_frame, 
            end_frame=self.end_frame,
            file_uuid=self.merge_uuid
        )

    def _export_merge(self):
        from reveries.common import get_fps
        
        output_path = r'{}/{}'.format(self.staging_dir, self.merge_file_name)
        stage = Usd.Stage.CreateInMemory()
        root_layer = stage.GetRootLayer()
        UsdGeom.Xform.Define(stage, "/ROOT")

        # Reset vis
        src_stage = usd_utils.open_stage(self.source_outpath)

        #
        root_p_path = self.top_grp.rsplit('/ROOT')[0]
        root_p_prim = src_stage.GetPrimAtPath(root_p_path)
        src_xform = UsdGeom.Xform(root_p_prim)
        export_prim = stage.GetPrimAtPath('/ROOT')
        export_xform = UsdGeom.Xform(export_prim)
        self._set_vis_value(src_xform, export_xform)

        if self.export_ctl:
            root_layer.subLayerPaths.append(
                r'./{}'.format(CTL_NAME.format(file_uuid=self.merge_uuid))
            )

        folders = [f for f in os.listdir(self.staging_dir)
                   if os.path.isdir(r'{}/{}'.format(self.staging_dir,f))]
        for _folder in folders:
            pc_file = [f for f in os.listdir(f'{self.staging_dir}/{_folder}') \
                       if f.startswith('pc_prim_')]
            _prim_path = '/ROOT/{}'.format(_folder)
            UsdGeom.Xform.Define(stage, _prim_path)
            _prim = stage.GetPrimAtPath(_prim_path)
            _prim.GetReferences().SetReferences(
                [Sdf.Reference(r'./{}/{}'.format(_folder, pc_file[0]))]
            )

        # Set metadata
        stage.SetStartTimeCode(self.start_frame)
        stage.SetEndTimeCode(self.end_frame)

        root_prim = stage.GetPrimAtPath('/ROOT')
        stage.SetDefaultPrim(root_prim)

        stage.SetFramesPerSecond(get_fps())
        stage.SetTimeCodesPerSecond(get_fps())

        stage.GetRootLayer().Export(output_path)
        log.info('Export merge to {}'.format(output_path))

    def _export_source(self, outpath):
        import maya.cmds as cmds
        from reveries.maya.usd import maya_export

        if self.export_ctl:
            ctrl_export.CtrlDataExporter.copy_ctrl(self.export_node)

        # r'HanMaleA_rig_02:HanMaleA_model_01_:Geometry'
        cmds.select(self.export_node)
        if cmds.objExists(CTL_GRP_NAME):
            cmds.select(CTL_GRP_NAME, add=True)

        frame_range = [self.start_frame, self.end_frame]
        exporter = maya_export.MayaUsdExporter(
            export_path=outpath, frame_range=frame_range, node=self.export_node)
        exporter.filter = [
            'parentConstraint', 'scaleConstraint', 'pointConstraint',
            'orientConstraint', 'aimConstraint'
        ]
        exporter.mergeTransformAndShape = True
        exporter.animation = True
        exporter.frame_step = self.frame_step
        exporter.frame_sample = self.frame_sample
        exporter.default_prim = self.default_prim
        exporter.export(force=True)

        if cmds.objExists(CTL_GRP_NAME):
            cmds.delete(CTL_GRP_NAME)

        cmds.select(cl=True)

        # TODO: Get shape_merge value from rig publish data

    def _export_authored_data(self, outpath, root_usd_path):
        # Check has proxy group
        has_proxy = False  # self._check_has_proxy()

        pe = PointCacheExtractor(
            self.source_outpath,
            root_usd_path=root_usd_path,  # self.root_usd_path,
            has_proxy=has_proxy
        )
        pe.export(outpath)

    def _export_prim(self, outpath, mod_data, data_file_name):
        from pxr import Usd, UsdGeom
        from reveries.common import get_publish_files, get_fps
        from reveries.common.usd.utils import get_UpAxis

        # Get asset id
        _filter = {"type": "asset", "name": self.asset_name}
        asset_data = io.find_one(_filter)
        asset_id = asset_data['_id']

        # Get asset prim usd file
        _filter = {
            "type": "subset",
            "name": "assetPrim",
            "parent": asset_id
        }

        asset_prim_usd = mod_data['asset_prim_file']

        # Generate usd file
        stage = Usd.Stage.CreateInMemory()
        UsdGeom.Xform.Define(stage, "/ROOT")
        root_prim = stage.GetPrimAtPath('/ROOT')

        root_layer = stage.GetRootLayer()
        root_layer.subLayerPaths.append(r'./{}'.format(data_file_name))
        root_layer.subLayerPaths.append(asset_prim_usd)

        mod_info = mod_data['mod_info'].split(':')
        mod_var = root_prim.GetVariantSet("modelVariant")
        mod_var.SetVariantSelection(mod_info[0])
        if len(mod_info) == 2:
            lod_var = root_prim.GetVariantSet("switchLOD")
            lod_var.SetVariantSelection(mod_info[1])

        # Set metadata
        stage.SetDefaultPrim(root_prim)
        stage.SetStartTimeCode(self.start_frame)
        stage.SetEndTimeCode(self.end_frame)
        stage.SetFramesPerSecond(get_fps())
        stage.SetTimeCodesPerSecond(get_fps())
        UsdGeom.SetStageUpAxis(stage, get_UpAxis(host="Maya"))

        stage.GetRootLayer().Export(outpath)

    def _check_has_proxy(self):
        import maya.cmds as cmds

        ts_children = cmds.listRelatives(
            self.export_node,
            allDescendents=True,
            fullPath=True,
            type='transform'
        )

        # if not ts_children or not self.out_cache:
        #     return False
        #
        # for _cache in self.out_cache + ts_children:
        #     if '_proxy' in _cache:
        #         return True

        return False

    def export_override_active(self):
        over_file_name = OVER_ACTIVE.format(file_uuid=self.merge_file_name)

        src_merge_file = r'{}/{}'.format(self.staging_dir, self.merge_file_name)
        over_active_file = r'{}/{}'.format(self.staging_dir, over_file_name)

        if not os.path.exists(src_merge_file):
            return

        folders = [f for f in os.listdir(self.staging_dir) if os.path.isdir(r'{}/{}'.format(self.staging_dir,f))]
        if len(folders) <= 1:
            return

        # Check merge usd has over active sublayer
        src_layer = Sdf.Layer.FindOrOpen(src_merge_file)
        sublayers = src_layer.subLayerPaths

        if './over_active.usda' in sublayers:
            return

        # Open src stage without cache
        # mask = Usd.StagePopulationMask()
        # mask.Add("/ROOT")
        # src_stage = Usd.Stage.OpenMasked(src_merge_file, mask)
        src_stage = usd_utils.open_stage(src_merge_file)

        # Create override stage
        over_stage = Usd.Stage.CreateInMemory()

        root_prim = src_stage.GetPrimAtPath('/ROOT')

        for prim in root_prim.GetAllChildren():
            prim_path = str(prim.GetPath())
            if 'xgenlegacy' in prim_path.lower():
                over_prim = over_stage.OverridePrim(prim_path)
                over_prim.SetActive(False)
                continue

            if prim_path.lower().endswith('low'):
                over_prim = over_stage.OverridePrim(prim_path)
                over_prim.SetActive(False)
                continue

            over_prim = over_stage.OverridePrim(prim_path)
            over_xform = UsdGeom.Xform(over_prim)
            over_vis = over_xform.CreateVisibilityAttr()
            over_vis.Set('inherited')

            over_prim = over_stage.OverridePrim(r'{}/MOD'.format(prim_path))
            over_xform = UsdGeom.Xform(over_prim)
            over_vis = over_xform.CreateVisibilityAttr()
            over_vis.Set('inherited')

        root_prim = over_stage.GetPrimAtPath("/ROOT")
        over_stage.SetDefaultPrim(root_prim)

        over_stage.GetRootLayer().Export(over_active_file)
        # print(over_stage.GetRootLayer().ExportToString())
        log.info('Export override active usd: {}'.format(over_active_file))

        # Update merge usd
        root_layer = src_stage.GetRootLayer()
        root_layer.subLayerPaths.append('./{}'.format(over_file_name))

        src_stage.GetRootLayer().Export(src_merge_file)
        # print(src_stage.GetRootLayer().ExportToString())
        log.info('Update override active usd: {}'.format(src_merge_file))


class CFXPointCacheExtractor(PointCacheExtractor):
    """
    Export point cache only.
    """
    def __init__(
            self, source_path=None, shot_time=None, root_usd_path=None,
            has_proxy=None, **kwargs
    ):
        super(CFXPointCacheExtractor, self).__init__(
            source_path=source_path, shot_time=shot_time,
            root_usd_path=root_usd_path, has_proxy=has_proxy, **kwargs
        )

        self.disable_prim = []
        self.cfx = True

        self.out_cache = []
        if kwargs.get('out_cache', []):
            self.out_cache = [m.split(':')[-1] for m in kwargs.get('out_cache', [])]

    def _process(self, save_path):
        from reveries.common import get_fps
        from reveries.common.usd.utils import get_UpAxis

        self._create_stage()

        # Update source stage
        export_stage = self._reset_model_hierarchy()

        delete_prims = []
        for prim in export_stage.TraverseAll():
            # if prim.GetTypeName() in self.skip_prims:
            #     continue

            if prim.GetTypeName() in self.del_prims:
                delete_prims.append(prim.GetPath())

            for attr in self.del_attrs:
                prim.RemoveProperty(attr)

            if prim.GetTypeName() in ['Mesh']:
                prim.SetSpecifier(Sdf.SpecifierOver)
                prim.SetTypeName('')

                mesh = UsdGeom.Mesh.Define(export_stage, prim.GetPath())
                joint_weights_attr = mesh.GetPrim().CreateAttribute(
                    "primvars:skel:jointWeights",
                    Sdf.ValueTypeNames.FloatArray,
                    custom=False,
                )
                joint_weights_attr.Set(Vt.FloatArray())

                if self.out_cache:
                    if str(prim.GetName()) not in self.out_cache:
                        delete_prims.append(prim.GetPath())

        if delete_prims:
            for _prim in delete_prims:
                export_stage.RemovePrim(_prim)

        # Reset root vis value
        self._reset_vis_value(export_stage)

        # Set fps and axis
        export_stage.SetFramesPerSecond(get_fps())
        export_stage.SetTimeCodesPerSecond(get_fps())
        UsdGeom.SetStageUpAxis(export_stage, get_UpAxis(host="Maya"))

        export_stage.Export(save_path)


class CFXPointCacheExporter(PointCacheExporter):
    def __init__(
            self,
            output_dir=None, export_node=None, ani_sub_ver_id='',
            frame_range=[], asset_name=None, out_cache=None,
            look_variant=None, export_ctl=False, cfx=True, **kwargs
    ):
        super(CFXPointCacheExporter, self).__init__(
            output_dir=output_dir, export_node=export_node,
            frame_range=frame_range, asset_name=asset_name, out_cache=out_cache,
            look_variant=look_variant, export_ctl=export_ctl, cfx=cfx, **kwargs
        )

        self.cfx = cfx
        self.export_ctl = export_ctl

        self.shot = io.find_one({
            'name': os.environ.get('AVALON_ASSET'), 'type': 'asset'})
        self.ani_sub_version = io.find_one({
            '_id': io.ObjectId(ani_sub_ver_id), 'type': 'version'
        })
        # self.ani_subset
        assert self.ani_sub_version, \
            "Cant found animation subset \"{}\" in {}.".format(
                kwargs.get('ani_subset', ''), self.shot['name']
            )
        
        self.asset = None
        self.rig_sub = None
        self._get_dependency()

        self._validation()

        self.over_mesh_vis_path = r'{}/{}'.format(self.staging_dir, MESH_OVER_VIS_NAME)
    
    def _validation(self):
        if self.ani_subset['data']['families'][0] in ['reveries.usd.skeletoncache']:
            assert self.asset, "Cant found asset in cache {}".format(self.ani_subset['name'])
    
    def _get_dependency(self):
        self.ani_subset = io.find_one({'_id': self.ani_sub_version['parent']})

        # Get assetPrim
        ani_sub_dps = self.ani_sub_version['data'].get('dependencies', {})
        for _dps_id in ani_sub_dps.keys():
            _sub_ver = io.find_one({'_id': io.ObjectId(_dps_id)})
            if not _sub_ver:
                continue
            _sub = io.find_one({'_id': _sub_ver['parent']})
            if not _sub:
                continue
            if _sub['data']['families'][0] not in ['reveries.rig']:
                continue

            self.rig_sub = _sub
            self.asset = io.find_one({'_id': _sub['parent']})

        # Get aniPrim
        self.aniPrim_subset = io.find_one({
            'data.families': 'reveries.ani.usd',
            'type': 'subset',
            'parent': self.shot['_id']
        })
        self.aniPrim_version = io.find_one({
            'type': 'version',
            'parent': self.aniPrim_subset['_id']}, sort=[('name', -1)]
        )

    def _export_authored_data(self, outpath, root_usd_path):
        # Check has proxy group
        has_proxy = False  # self._check_has_proxy()

        pe = CFXPointCacheExtractor(
            self.source_outpath,
            root_usd_path=root_usd_path,  # self.root_usd_path,
            has_proxy=has_proxy,
            out_cache=self.out_cache,
            cfx=self.cfx
        )
        pe.export(outpath)

    def _export_prim(self, outpath, mod_data):
        "Skip export in cfx"
        return
    
    def strip_prefix_until_root(self, path):
        parts = path.strip("/").split("/")
        if "ROOT" in parts:
            root_index = parts.index("ROOT")
            parts = parts[root_index:]
            return "/" + "/".join(parts)
        else:
            return path
    
    def _maya_path_to_usd_prim_path(self, maya_long_path):
        """
        Convert Maya long path to USD prim path.
        Insert 'MOD' after the second 'ROOT' in the path.
        """
        components = maya_long_path.lstrip('|').split('|')
        # Remove namespace
        components = [re.sub(r'.*?:', '', comp) for comp in components]
        root_count = 0
        prim_path = []
        for comp in components:
            prim_path.append(comp)
            if comp == 'ROOT':
                root_count += 1
                if root_count == 2:
                    prim_path.append('MOD')
        return '/' + '/'.join(prim_path[1:])
    
    def _export_over_mesh_vis(self):
        
        mesh_name = []
        stage = Usd.Stage.CreateInMemory()
        UsdGeom.Xform.Define(stage, "/ROOT")
        root_prim = stage.GetPrimAtPath('/ROOT')

        for _cache_path in self.out_cache:
            usd_mesh_path = self._maya_path_to_usd_prim_path(_cache_path)
            stage.OverridePrim(usd_mesh_path)

            mesh_prim = stage.GetPrimAtPath(usd_mesh_path)
            xform = UsdGeom.Xform(mesh_prim)
            over_vis = xform.CreateVisibilityAttr()
            over_vis.Set("invisible")

            mesh_name.append(usd_mesh_path.split('/')[-1])

        assetPrim_path = usd_utils.get_asset_usd(asset_id=self.asset['_id'])
        asset_stage = usd_utils.open_stage(assetPrim_path)
        for prim in asset_stage.TraverseAll():
            prim_path = str(prim.GetPath())

            if '/MOD/' not in prim_path:
                continue

            if prim.GetTypeName() not in ['Mesh']:
                continue

            if str(prim.GetName()) in mesh_name:
                continue
            
            cfx_prim_path = prim_path.replace('/ROOT/MOD', '/ROOT/Cfx/MOD')
            stage.OverridePrim(cfx_prim_path)

            mesh_prim = stage.GetPrimAtPath(cfx_prim_path)
            xform = UsdGeom.Xform(mesh_prim)
            over_vis = xform.CreateVisibilityAttr()
            over_vis.Set("invisible")

        stage.SetDefaultPrim(root_prim)
        stage.GetRootLayer().Export(self.over_mesh_vis_path)
        log.info('Export merge to {}'.format(self.over_mesh_vis_path))

    def _export_merge(self):
        from reveries.common import get_fps

        if self.ani_subset['data']['families'][0] in ['reveries.usd.skeletoncache']:
            self._export_over_mesh_vis()

        output_path = r'{}/{}'.format(self.staging_dir, self.merge_file_name)

        stage = Usd.Stage.CreateInMemory()
        UsdGeom.Xform.Define(stage, "/ROOT")
        root_prim = stage.GetPrimAtPath('/ROOT')
        root_layer = stage.GetRootLayer()

        folders = [f for f in os.listdir(self.staging_dir)
                   if os.path.isdir(r'{}/{}'.format(self.staging_dir, f))]
        
        pc_grp_name = self._get_ani_grp_name()

        # from pprint import pprin
        # pprint(self.model_data)

        for _folder in folders:
            if self.ani_subset['data']['families'][0] in ['reveries.usd.skeletoncache']:

                # _key = '{}:{}'.format(self.rig_ns, _folder.replace('__', '_:'))
                # if _key not in self.model_data:
                #     continue
                # _prim_path = self.strip_prefix_until_root(self.model_data[_key]['usd_prim_path'])
                # _prim_path = '/ROOT/Group/Geometry/modelDefault/ROOT'
                # stage.OverridePrim(_prim_path)

                assetPrim_path = usd_utils.get_asset_usd(asset_id=self.asset['_id'])
                _prim_path = '/ROOT/Cfx'
                UsdGeom.Xform.Define(stage, _prim_path)

                _prim = stage.GetPrimAtPath(_prim_path)
                _prim.SetMetadata("kind", 'component')
                _prim.GetReferences().AddReference(
                    assetPath=r'./{}/{}'.format(_folder, DATA_NAME),
                    primPath='/ROOT'
                )
                _prim.GetReferences().AddReference(
                    assetPath=assetPrim_path,
                )

            else:
                _prim_path = '/ROOT/{}'.format(_folder)
                UsdGeom.Xform.Define(stage, _prim_path)

                _prim = stage.GetPrimAtPath(_prim_path)
                _prim.SetMetadata("kind", 'component')
                _prim.GetReferences().AddReference(
                    assetPath=r'./{}/{}'.format(_folder, DATA_NAME),
                    primPath='/ROOT'
                )

        # Add ani usd
        ani_latest_path = get_publish_files.get_files(
            self.aniPrim_subset["_id"], key='latestFileName').get('USD', "")
        root_prim.GetReferences().AddReference(
            assetPath=ani_latest_path,
            primPath=pc_grp_name
        )

        if os.path.exists(self.over_mesh_vis_path):
            root_layer.subLayerPaths.append(r'./{}'.format(MESH_OVER_VIS_NAME))

        # Set metadata
        stage.SetStartTimeCode(self.start_frame)
        stage.SetEndTimeCode(self.end_frame)

        stage.SetDefaultPrim(root_prim)

        stage.SetFramesPerSecond(get_fps())
        stage.SetTimeCodesPerSecond(get_fps())

        stage.GetRootLayer().Export(output_path)
        log.info('Export merge to {}'.format(output_path))

    def export_override_active(self):
        return

    def _get_ani_grp_name(self):
        return self.aniPrim_version['data'].get('usd_data', {}).get(
            str(self.ani_subset['_id']), {}).get(
            'usd_grp_path', ''
        )

    def _export_source(self, outpath):
        import maya.cmds as cmds
        from reveries.maya.usd import maya_export

        # r'HanMaleA_rig_02:HanMaleA_model_01_:Geometry'
        cmds.select(self.out_cache)

        frame_range = [self.start_frame, self.end_frame]
        exporter = maya_export.MayaUsdExporter(
            export_path=outpath, frame_range=frame_range, node=self.out_cache)
        exporter.filter = [
            'parentConstraint', 'scaleConstraint', 'pointConstraint',
            'orientConstraint', 'aimConstraint'
        ]
        exporter.mergeTransformAndShape = True
        exporter.animation = True
        exporter.frame_step = self.frame_step
        exporter.frame_sample = self.frame_sample
        exporter.export(force=True)

        cmds.select(cl=True)

        # TODO: Get shape_merge value from rig publish data
