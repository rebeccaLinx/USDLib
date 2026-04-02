
import os
import uuid
import logging

from avalon import io
from pxr import Usd, UsdGeom, Sdf

FILE_NAME = 'mtoa_attr.usda'
log = logging.getLogger("mtoa_attr_export")


class ModelMtoaAttributeExport(object):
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
        mesh_light_shape = cmds.ls(all_obj, long=True, type="aiMeshLight") or []

        for _obj in mesh_light_shape:
            _parent = cmds.listRelatives(_obj, parent=True, fullPath=True)
            _mesh = cmds.listRelatives(_parent, parent=True, fullPath=True)
            mesh_lights.append(_mesh[0])
        self.has_mesh_light = bool(mesh_lights)

        return mesh_lights