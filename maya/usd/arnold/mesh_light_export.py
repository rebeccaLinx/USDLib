
import os
import uuid
import logging

from avalon import io
from pxr import Usd, UsdGeom, Sdf

FILE_NAME = 'mesh_light.usda'
MESH_LIGHT_SHADER_GRP = '/ROOT/Looks/mesh_light_mtl'
log = logging.getLogger("mtoa_meshLight_export")


class MeshLightExport(object):
    def __init__(self, root_node=None, export_dir=None):
        self.root_node = root_node or '|ROOT'
        self.output_dir = export_dir or self._get_output_dir()
        self.tmp_path = r'{}/temp_{}'.format(self.output_dir, FILE_NAME)
        self.output_path = r'{}/{}'.format(self.output_dir, FILE_NAME)
        self.has_mesh_light = False

    def _get_output_dir(self):
        _dir = io.mapped_paths(r'C:/temp/usd_test_{}'.format(
            str(uuid.uuid4()).replace('-', '')[:5]))

        if not os.path.exists(_dir):
            os.makedirs(_dir)
            os.chmod(_dir, 777)
        return _dir

    def get_mesh_lights(self):
        import maya.cmds as cmds

        mesh_lights = []
        all_obj = cmds.listRelatives(self.root_node, allDescendents=True, fullPath=True)

        # region == old way, not support in houdini-20.5 == #
        mesh_light_shape = cmds.ls(all_obj, long=True, type="aiMeshLight") or []

        for _obj in mesh_light_shape:
            _parent = cmds.listRelatives(_obj, parent=True, fullPath=True)
            _mesh = cmds.listRelatives(_parent, parent=True, fullPath=True)
            mesh_lights.append(_mesh[0])
        # endregion == end == #

        mesh_shape = cmds.ls(all_obj, long=True, type="mesh") or []
        for _shape in mesh_shape:
            if cmds.attributeQuery('aiTranslator', node=_shape, ex=True):
                _value = cmds.getAttr('{}.aiTranslator'.format(_shape))
                if _value in ['mesh_light']:
                    _mesh = cmds.listRelatives(_shape, parent=True, fullPath=True)
                    mesh_lights.append(_mesh[0])

        self.has_mesh_light = bool(mesh_lights)

        return mesh_lights

    def _create_prim(self, prim_path, stage):
        _num = 2
        split_num = prim_path.count('/') + _num
        for _ in prim_path.split('/'):
            if split_num == _num:
                break
            _m = '/'.join(prim_path.split('/')[:_num])
            _num += 1
            UsdGeom.Xform.Define(stage, _m)

    def _create_scope_looks(self, stage):
        tag_path = MESH_LIGHT_SHADER_GRP
        if stage.GetPrimAtPath(tag_path):
            return

        self._create_prim(tag_path, stage)
        look_prim = stage.GetPrimAtPath('/ROOT/Looks')
        look_prim.SetTypeName('Scope')

    def _export(self):
        import maya.cmds as cmds

        mesh_lights = self.get_mesh_lights()
        if not mesh_lights:
            return

        log.info('mesh_lights : {}'.format(mesh_lights))
        cmds.select(mesh_lights)
        cmds.arnoldExportAss(
            mesh_lights, f=self.tmp_path, s=1,
            shadowLinks=1, mask=6399, lightLinks=1, fullPath=1
        )
        # log.info('Export tmp_path to :{}'.format(self.tmp_path))

        stage = Usd.Stage.Open(self.tmp_path)
        root_layer = stage.GetRootLayer()
        #
        target_type = "ArnoldNodeGraph"
        arnold_node_graph_prims = [prim for prim in stage.Traverse() if
                                   prim.GetTypeName() == target_type]

        # Print the paths of all found ArnoldNodeGraph primitives
        for _prim in arnold_node_graph_prims:
            print("Found ArnoldNodeGraph:", _prim.GetPath())
            _out_color_attr = _prim.GetAttribute('outputs:color')
            _cot = _out_color_attr.GetConnections()
            if not _cot:
                continue

            self._create_scope_looks(stage)

            _con_value = _cot[0]
            tag_prim_path = _con_value.GetPrimOrPrimVariantSelectionPath()
            tag_prim = stage.GetPrimAtPath(tag_prim_path)

            _new_path = r'{}/{}'.format(MESH_LIGHT_SHADER_GRP, tag_prim.GetName())
            Sdf.CopySpec(
                root_layer, tag_prim_path, root_layer, _new_path)

            # reconnection
            _out_color_attr.SetConnections(['{}.outputs:out'.format(_new_path)])

        # Delete unused primitive
        delete_prims = []
        for prim in stage.TraverseAll():
            if not str(prim.GetPath()).startswith('/ROOT'):
                delete_prims.append(prim.GetPath())
        if delete_prims:
            for _prim in delete_prims:
                stage.RemovePrim(_prim)

        # Set default prim
        root_prim = stage.GetPrimAtPath('/ROOT')
        stage.SetDefaultPrim(root_prim)

        stage.Export(self.output_path)
        log.info('Export mesh_light to : {}'.format(self.output_path))

        os.remove(self.tmp_path)

    def export(self):
        self._export()
