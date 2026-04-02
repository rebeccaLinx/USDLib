import os
import maya.cmds as cmds
import maya.api.OpenMaya as om
from pxr import Usd, UsdShade, UsdGeom, Sdf


class VrayShadersToUSD(object):

    def __init__(self, out_path=None, root_node=None):
        self.shaderMap = {}
        self.out_dir = os.path.dirname(out_path)
        self.root = root_node
        self.out_path = os.path.join(self.out_dir, os.path.basename(out_path))
        self.tmp_path = os.path.join(self.out_dir, 'look_src.usda')

    def _load_plugin(self):
        """
        Load usd plugin in current session
        """
        import maya.cmds as cmds
        plugins = [
            "pxrUsd", "pxrUsdPreviewSurface", "mayaUsdPlugin", "vrayformaya"]

        for plugin_name in plugins:
            cmds.loadPlugin(plugin_name, quiet=True)

    def exportUSD(self, scope="/ROOT/Looks"):
        assert self.root is not None

        self._load_plugin()

        cmds.select(self.root)
        cmds.usdExport(
            file=self.tmp_path,
            selection=True,
            mergeTransformAndShape=True,
            exportColorSets=False,
            exportUVs=False,
            exportVisibility=False,
            exportDisplayColor=False,
            stripNamespaces=True,
            shadingMode='vray',
        )
        print('tmp_path=', self.tmp_path)
        self.post_process()

    def post_process(self):
        # Remove MOD prim
        stage = Usd.Stage.Open(self.tmp_path)

        del_prims = [
            'Mesh'
        ]

        del_attrs = [
            'xformOp:translate:pivot', 'xformOpOrder'
        ]

        delete_prims = []
        for prim in stage.TraverseAll():

            if prim.GetTypeName() in del_prims:
                delete_prims.append(prim.GetPath())

            for attr in del_attrs:
                prim.RemoveProperty(attr)

            if prim.GetTypeName() in ['Shader']:
                _id = prim.GetAttribute('info:id').Get()
                if _id == 'vray:GeomDisplacedMesh':
                    shader = UsdShade.Shader.Define(stage, prim.GetPath())
                    shader.CreateInput(
                        'vray_displ_use', Sdf.ValueTypeNames.Int).GetAttr().Set(1)
                    shader.CreateInput(
                        'view_dep', Sdf.ValueTypeNames.Int).GetAttr().Set(1)
                    shader.CreateInput(
                        'use_globals', Sdf.ValueTypeNames.Int).GetAttr().Set(1)
        if delete_prims:
            for _prim in delete_prims:
                stage.RemovePrim(_prim)

        # print(stage.GetRootLayer().ExportToString())
        stage.Export(self.out_path)


def export(root_node, out_path=None):
    k = VrayShadersToUSD(out_path, root_node)
    k.exportUSD()
