import os


class MayaUsdExporter(object):
    EXT = "usd"
    TYPE = "usd"
    PLUGIN_NAMES = [
        "pxrUsd",
        "pxrUsdPreviewSurface",
        "mayaUsdPlugin"
    ]

    def __init__(self, export_path=None, frame_range=[], export_selected=True,
                 rename_uv_set=True, node=None, **kwargs):
        """
        :param export_path:(str) absolute path for export dir or file
        :param frame_range:(list) list with 2 elements, first and last frame
        :param export_selected:(bool) Selection export True/False
        :param rename_uv_set:(bool) Rename uv set name to "st"
        """
        import maya.cmds as cmds

        if not frame_range:
            self.first_frame = cmds.playbackOptions(query=True, ast=True)
            self.end_frame = cmds.playbackOptions(query=True, aet=True)
        else:
            self.first_frame, self.end_frame = frame_range

        self.export_selected = bool(export_selected) or False

        # common options
        self.node = node or 'ROOT'
        self.file_path = export_path
        self.frameRange = [self.first_frame, self.end_frame]
        self.selection = export_selected
        self.mergeTransformAndShape = True
        self.rename_uv_set = rename_uv_set

        # usd options
        self.exportColorSets = False
        self.exportUVs = False
        self.exportVisibility = True
        self.shadingMode = 'none'
        self.exportDisplayColor = False
        self.stripNamespaces = True
        self.filter = []

        self.animation = True
        self.nurbsCurves = True
        self.meshes = False
        self.eulerFilter = True

        self.default_prim = None

        self.frame_step = kwargs.get('frame_step', 1.0)
        self.frame_sample = kwargs.get('frame_sample', 0.0)

        self.load_plugin()

    def load_plugin(self):
        """
        Load usd plugin in current session
        """
        import maya.cmds as cmds

        if self.shadingMode == 'vray':
            self.PLUGIN_NAMES.append('vrayformaya')

        for plugin_name in self.PLUGIN_NAMES:
            try:
                cmds.loadPlugin(plugin_name, quiet=True)
            except Exception as e:
                pass

    def pre_process(self):
        if self.rename_uv_set:
            self._rename_uv_set("st")

    def post_process(self):
        if self.rename_uv_set:
            self._rename_uv_set("map1")

        return self.file_path

    def _rename_uv_set(self, new_name):
        import maya.cmds as cmds

        sel = self.node  # cmds.ls(sl=True)[0]

        meshs = cmds.listRelatives(
            sel, type="shape", allDescendents=True, path=True) or []
        for _mesh in meshs:
            uvset = cmds.polyUVSet(_mesh, query=True, currentUVSet=True)
            if uvset:
                if uvset[0] != new_name:
                    _all_sets = cmds.polyUVSet(_mesh, query=True, allUVSets=True)
                    if new_name in _all_sets:
                        cmds.polyUVSet(_mesh, currentUVSet=True, uvSet=new_name)
                    else:
                        cmds.polyUVSet(
                            _mesh, rename=True, newUVSet=new_name, uvSet=uvset[0])

    def export(self, plugin_name='usd', force=False):
        if force:
            self.usd_export_cmd()
            return self.file_path

        self.pre_process()

        if self.shadingMode == 'arnold':
            self.arnold_usd_export()
        elif plugin_name == 'usd':
            self.usd_export_cmd()
        else:
            self.al_export_cmd()

        return self.post_process()

    def usd_export_cmd(self):
        import maya.cmds as cmds

        if not self.animation:
            current_frame = cmds.currentTime(q=True)
            self.frameRange = [current_frame, current_frame]

        extra_args = {}
        if self.filter:
            extra_args['filterTypes'] = self.filter
        
        if self.default_prim:
            extra_args['defaultPrim'] = self.default_prim

        # Make sure that you have selected something in Maya before exporting
        # cmds.usdExport(
        cmds.mayaUSDExport(
            file=self.file_path,
            selection=self.selection,
            mergeTransformAndShape=self.mergeTransformAndShape,
            exportColorSets=self.exportColorSets,
            exportUVs=self.exportUVs,
            exportVisibility=self.exportVisibility,
            exportDisplayColor=self.exportDisplayColor,
            stripNamespaces=self.stripNamespaces,
            frameRange=self.frameRange,
            defaultMeshScheme='none',  # normals
            shadingMode=self.shadingMode,
            eulerFilter=self.eulerFilter,
            frameStride=self.frame_step,
            frameSample=self.frame_sample,
            **extra_args
        )

    def al_export_cmd(self):
        import maya.cmds as cmds

        cmds.AL_usdmaya_ExportCommand(
            file=self.file_path,
            selected=self.selection,
            animation=self.animation,
            nurbsCurves=self.nurbsCurves,
            mergeTransforms=self.mergeTransformAndShape,
            frameRange=self.frameRange,
            meshes=self.meshes
        )

    def arnold_usd_export(self):
        import maya.cmds as cmds
        from maya import mel

        if not self.animation:
            self.first_frame = cmds.currentTime(q=True)
            self.end_frame = cmds.currentTime(q=True)
        mel.eval('file -force -options ";'
                 'exportUVs=1;'
                 'exportSkels=explicit;exportSkin=explicit;'
                 'exportBlendShapes=0;exportDisplayColor=1;;'
                 'exportColorSets={color_set};exportComponentTags=0;'
                 'defaultMeshScheme=none;animation=0;eulerFilter=0;'
                 'staticSingleSample=0;'
                 'startTime={s};endTime={e};frameStride=1;'
                 'frameSample=0.0;defaultUSDFormat=usda;'
                 'parentScope=;shadingMode=useRegistry;'
                 'convertMaterialsTo=[UsdPreviewSurface];'
                 'exportInstances=1;exportVisibility=1;'
                 'mergeTransformAndShape={merge};stripNamespaces=1;'
                 'jobContext=[Arnold];materialsScopeName=Looks" '
        '-typ "USD Export" -pr -es "{file_path}";'.format(
            file_path=self.file_path.replace('\\', '/'),
            s=self.first_frame, e=self.end_frame,
            merge=self._bool_to_int(self.mergeTransformAndShape),
            color_set=self._bool_to_int(self.exportColorSets)
        ))

    def _bool_to_int(self, value):
        if value:
            return 1
        else:
            return 0
