import os
import maya.cmds as cmds
import maya.api.OpenMaya as om
from pxr import Usd, UsdShade, UsdGeom, Sdf

from reveries.common.usd import utils as usd_utils

FILE_NAME = 'look.usd'
SRC_NAME = 'look_src.usd'
MTL_NAME = 'mtl.usda'


class ArnoldShadersToUSD(object):

    def __init__(self, out_dir=None, root_node=None, mask=None, **kwargs):
        self.shaderMap = {}

        self.out_dir = out_dir
        self.root = root_node
        self.out_path = os.path.join(self.out_dir, FILE_NAME)
        self.mtl_path = os.path.join(self.out_dir, MTL_NAME)
        self.tmp_path = os.path.join(self.out_dir, SRC_NAME)
        self.mask = mask or 14591
        self.start_frame = kwargs.get('start_frame')
        self.end_frame = kwargs.get('end_frame')
        self.del_src = kwargs.get('del_src', False)

    def _load_plugin(self):
        """
        Load usd plugin in current session
        """
        import maya.cmds as cmds
        plugins = ["mayaUsdPlugin"]

        for plugin_name in plugins:
            cmds.loadPlugin(plugin_name, quiet=True)

    def _create_prim(self, prim_path, stage):
        _num = 2
        split_num = prim_path.count('/') + _num
        for _ in prim_path.split('/'):
            if split_num == _num:
                break
            _m = '/'.join(prim_path.split('/')[:_num])
            _num += 1
            UsdGeom.Xform.Define(stage, _m)

    def export(self):
        import maya.cmds as cmds
        assert self.root is not None

        self._load_plugin()

        # Export source
        export_data = {}
        if self.start_frame and self.end_frame:
            export_data = {
                'startFrame': self.start_frame,
                'endFrame': self.end_frame
            }

        cmds.select(self.root)
        cmds.arnoldExportAss(
            self.root, f=self.tmp_path, s=1,
            # exportPrefix='/ROOT/Looks/',
            shadowLinks=0, mask=self.mask, lightLinks=0,
            forceTranslateShadingEngines=1,
            boundingBox=0, fullPath=1, exportAllShadingGroups=1,
            expandProcedurals=0, cam='persp',
            **export_data
        )

        self._export_mtl_usd()
        self._export_look_usd()

        if self.del_src:
            os.remove(self.tmp_path)

    def _export_look_usd(self):
        stage = Usd.Stage.CreateInMemory()

        look_path = r'/ROOT/Looks/mtl'
        self._create_prim(look_path, stage)
        look_prim = stage.GetPrimAtPath('/ROOT/Looks')
        look_prim.SetTypeName('Scope')

        _prim = stage.GetPrimAtPath(look_path)
        _prim.GetReferences().SetReferences(
            [Sdf.Reference(r'./{}'.format(MTL_NAME))]
        )

        # Create ROOT define
        root_prim = stage.GetPrimAtPath('/ROOT')
        stage.SetDefaultPrim(root_prim)

        stage.GetRootLayer().Export(self.out_path)

    def _export_mtl_usd(self):
        import maya.cmds as cmds

        # # Copy stage
        # src_stage = usd_utils.open_stage(
        #     self.tmp_path, add_mask='mrl')
        # new_layer = Sdf.Layer.CreateAnonymous()
        # new_layer.TransferContent(src_stage.GetRootLayer())
        # stage = Usd.Stage.Open(new_layer)
        # src_stage = None

        stage = Usd.Stage.Open(self.tmp_path)

        del_prim_path = [
            '/ROOT/Looks/ROOT', '/Render', '/persp', '/defaultColorMgtGlobals',
            '/ROOT'
        ]
        for _path in del_prim_path:
            _prim = stage.GetPrimAtPath(_path)
            if _prim:
                stage.RemovePrim(_path)

        root_prim = stage.GetPrimAtPath('/ROOT')
        stage.SetDefaultPrim(root_prim)

        # Double check texture file path
        for prim in stage.TraverseAll():
            if prim.GetTypeName() not in ['Shader']:
                continue
            if not prim.HasAttribute('inputs:filename'):
                continue

            file_attr = prim.GetAttribute('inputs:filename')
            if not file_attr:
                continue

            if file_attr.GetTypeName() == 'string':
                tx_path = file_attr.Get()
                file_attr.Set(tx_path.replace('\\', '/').replace('<udim>', '<UDIM>'))
            elif file_attr.GetTypeName() == 'asset':
                if file_attr.Get():
                    tx_path = file_attr.Get().path
                    file_attr.Set(tx_path.replace('\\', '/').replace('<udim>', '<UDIM>'))

        root_prim = stage.GetPrimAtPath('/mtl')
        stage.SetDefaultPrim(root_prim)

        stage.Export(self.mtl_path)


def export(root_node, out_dir=None, mask=None, **kwargs):
    k = ArnoldShadersToUSD(out_dir, root_node, mask=mask, **kwargs)
    k.export()
