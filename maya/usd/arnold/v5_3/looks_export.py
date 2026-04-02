import os
import maya.cmds as cmds
import maya.api.OpenMaya as om
from pxr import Usd, UsdShade, UsdGeom, Sdf

FILE_NAME = 'look.usd'
SRC_NAME = 'look_src.usd'


class ArnoldShadersToUSD(object):

    def __init__(self, out_dir=None, root_node=None, mask=None, **kwargs):
        self.shaderMap = {}

        self.out_dir = out_dir
        self.root = root_node
        self.out_path = os.path.join(self.out_dir, FILE_NAME)
        self.tmp_path = os.path.join(self.out_dir, SRC_NAME)
        self.mask = mask or 2056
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

    def exportUSD(self):
        import maya.cmds as cmds
        assert self.root is not None

        self._load_plugin()

        export_data = {}
        if self.start_frame and self.end_frame:
            export_data = {
                'startFrame': self.start_frame,
                'endFrame': self.end_frame
            }

        cmds.select(self.root)

        cmds.arnoldExportAss(
            self.root, f=self.tmp_path, s=1, exportPrefix='/ROOT/Looks/',
            shadowLinks=0, mask=self.mask, lightLinks=0,
            forceTranslateShadingEngines=1,
            boundingBox=0, fullPath=1, exportAllShadingGroups=1,
            expandProcedurals=0,
            **export_data
        )
        # mask 24: without ocio

        # mel.eval('file -force -options ";'
        #          'exportUVs=1;'
        #          'exportSkels=explicit;exportSkin=explicit;'
        #          'exportBlendShapes=0;exportDisplayColor=1;;'
        #          'exportColorSets={color_set};exportComponentTags=0;'
        #          'defaultMeshScheme=none;animation=0;eulerFilter=0;'
        #          'staticSingleSample=0;frameStride=1;'
        #          'frameSample=0.0;defaultUSDFormat=usda;'
        #          'parentScope=;shadingMode=useRegistry;'
        #          'convertMaterialsTo=[UsdPreviewSurface];'
        #          'exportInstances=1;exportVisibility=1;'
        #          'mergeTransformAndShape={merge};stripNamespaces=1;'
        #          'jobContext=[Arnold];materialsScopeName=Looks" '
        #          '-typ "USD Export" -pr -es "{file_path}";'.format(
        #     file_path=self.tmp_path.replace('\\', '/'),
        #     merge=False,
        #     color_set=False
        # ))
        # print('tmp_path=', self.tmp_path)
        self.post_process()

        if self.del_src:
            os.remove(self.tmp_path)

    def post_process(self):
        import maya.cmds as cmds

        stage = Usd.Stage.Open(self.tmp_path)

        del_prim_path = '/ROOT/Looks/ROOT'
        _prim = stage.GetPrimAtPath(del_prim_path)
        if _prim:
            stage.RemovePrim(del_prim_path)

        root_prim = stage.GetPrimAtPath('/ROOT')
        stage.SetDefaultPrim(root_prim)

        # Fix primitive type
        _prim_path = "/ROOT"
        prim = stage.GetPrimAtPath(_prim_path)
        prim.SetTypeName('Xform')

        _prim_path = "/ROOT/Looks"
        prim = stage.GetPrimAtPath(_prim_path)
        prim.SetTypeName('Scope')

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
                file_attr.Set(tx_path.replace('\\', '/'))
            elif file_attr.GetTypeName() == 'asset':
                if file_attr.Get():
                    tx_path = file_attr.Get().path
                    file_attr.Set(tx_path.replace('\\', '/'))

        stage.Export(self.out_path)

        # Fix asset parameter issue
        mtoa_ver = cmds.pluginInfo("mtoa.mll", query=True, version=True)
        if not mtoa_ver.startswith('5.2'):
            return
        usd_data = Sdf.Layer.FindOrOpen(self.out_path)
        str_usd_data = usd_data.ExportToString()
        str_usd_data = str_usd_data.replace(
            'string inputs:filename = "', 'asset inputs:filename = @')
        for _format in ['exr', 'jpg', 'png', 'tx', 'bmp', 'tga']:
            str_usd_data = str_usd_data.replace(
                '.{}"'.format(_format), '.{}@'.format(_format))
        with open(self.out_path, "r+") as _file:
            _file.seek(0)
            _file.write(str_usd_data)
            _file.truncate()

    def post_process_0117(self):
        # Remove MOD prim
        stage = Usd.Stage.Open(self.tmp_path)

        del_prims = [
            'Mesh',  #  'Xform'
        ]

        del_attrs = [
            'xformOp:translate:pivot', 'xformOpOrder'
        ]

        delete_prims = []
        for prim in stage.TraverseAll():

            if prim.GetTypeName() in del_prims:
                delete_prims.append(prim.GetPath())
                _prim_path = prim.GetPath()
                # print(prim.GetParent().GetPath())
                # delete_prims.append(prim.GetPath())
                delete_prims.append(prim.GetParent().GetPath())

            for attr in del_attrs:
                prim.RemoveProperty(attr)

        if delete_prims:
            for _prim in delete_prims:
                stage.RemovePrim(_prim)

        # print(stage.GetRootLayer().ExportToString())
        stage.Export(self.out_path)


def export(root_node, out_dir=None, mask=None, **kwargs):
    k = ArnoldShadersToUSD(out_dir, root_node, mask=mask, **kwargs)
    k.exportUSD()
