import os
import shutil
import logging

from pxr import Usd, UsdGeom, UsdSkel, Sdf

from avalon import io

from reveries.common import get_publish_files
from reveries.common import get_fps
from reveries.common.usd import utils


GEOM_NAME = 'geom.usd'
GEOM_SRC_NAME = 'geom_src.usd'
GEOM_BASE_NAME = 'geom_base.usd'
GEOM_ALL_NAME = 'geom_all.usd'
GEOM_VAR_NAME = 'geom_var_{}.usd'

MTOA_OVER_NAME = 'mtoa_override.usda'
MTOA_SBD_MAPPING = {
    1: 'catclark',
    2: 'linear'
}


class ModelUSDExport(object):
    def __init__(self, output_dir, publish=False, **kwargs):
        if not os.path.isdir(output_dir):
            os.makedirs(output_dir)

        self.output_dir = output_dir
        self.output_path = r'{}/{}'.format(output_dir, GEOM_NAME)
        self.output_src = r'{}/{}'.format(output_dir, GEOM_SRC_NAME)
        self.output_base = r'{}/{}'.format(output_dir, GEOM_BASE_NAME)

        # self.shot_name = shot_name
        self.publish = publish
        self.shape_merge = kwargs.get('shape_merge', True)
        self.mod_maya_root = '|ROOT'
        self.project = io.find_one({'type': 'project'})
        # self.ple_step = kwargs.get('ple_step')
        self.use_mtoa_plugin = False

        #
        self.maya_var_data = {}
        self.maya_lod_data = {}
        self.out_file_names = []

        self.log = logging.getLogger('MayaModelExporter')
        # self._export()

    def export(self):
        self._export()

    def _export(self):
        self._get_extra_data()
        self._export_src()
        self.out_file_names.append(GEOM_NAME)

        # Export mtoa data
        has_mota = self._export_mtoa_data()

        #
        if not self.maya_var_data and not self.maya_lod_data:
            if os.path.exists(self.output_path):
                os.remove(self.output_path)

            if has_mota:
                self._export_mtoa_merge()
            else:
                os.rename(self.output_src, self.output_path)
            self.log.info('Save geom : {}'.format(self.output_path))
            return

        # Export variant data
        self._export_split()
        self._export_merge()

    def _export_mtoa_merge(self):

        os.rename(self.output_src, self.output_base)
        self.out_file_names.append(GEOM_BASE_NAME)

        stage = Usd.Stage.CreateInMemory()
        root_layer = stage.GetRootLayer()

        UsdGeom.Xform.Define(stage, "/ROOT")
        root_prim = stage.GetPrimAtPath('/ROOT')
        stage.SetDefaultPrim(root_prim)

        root_layer.subLayerPaths.append(r'./{}'.format(MTOA_OVER_NAME))
        root_layer.subLayerPaths.append(r'./{}'.format(GEOM_BASE_NAME))

        stage.GetRootLayer().Export(self.output_path)

    def _export_mtoa_data(self):
        import maya.cmds as cmds

        items = cmds.listRelatives('|ROOT', fullPath=True, allDescendents=True) or []
        subd_meshes = {}
        for _item in items:
            if cmds.objectType(_item) in ['mesh']:
                if cmds.attributeQuery('aiSubdivType', node=_item, ex=True):
                    if cmds.getAttr('{}.aiSubdivType'.format(_item)):
                        _xform = cmds.listRelatives(_item, parent=True, path=True, fullPath=True)[0]
                        subd_meshes.setdefault(_xform, dict()).update({
                            'sbd_type': cmds.getAttr('{}.aiSubdivType'.format(_item)),
                            'sbd_iteration': cmds.getAttr('{}.aiSubdivIterations'.format(_item))
                        })

        if not subd_meshes:
            return False

        output_path = r'{}/{}'.format(self.output_dir, MTOA_OVER_NAME)

        #
        stage = Usd.Stage.CreateInMemory()
        for _mesh_path, _sbd_data in subd_meshes.items():
            _mesh_path = _mesh_path.replace('|', '/')
            if not _mesh_path.startswith('/ROOT/MOD'):
                _mesh_path = '/ROOT/MOD/{}'.format(_mesh_path.split('/ROOT/')[-1])

            stage.OverridePrim(_mesh_path)

            _prim = stage.GetPrimAtPath(_mesh_path)

            # karma attribute
            _prim.CreateAttribute(
                'subdivisionScheme', Sdf.ValueTypeNames.Token).Set('catmullClark')
            _prim.CreateAttribute(
                'triangleSubdivisionRule', Sdf.ValueTypeNames.Token).Set('catmullClark')

            # arnold attribute
            subdiv_iterations_attr = _prim.CreateAttribute(
                "primvars:arnold:subdiv_iterations", Sdf.ValueTypeNames.Int)
            subdiv_iterations_attr.Set(_sbd_data['sbd_iteration'])
            subdiv_iterations_attr.SetMetadata('interpolation', 'constant')

            subdiv_type_attr = _prim.CreateAttribute(
                "primvars:arnold:subdiv_type", Sdf.ValueTypeNames.String)
            subdiv_type_attr.Set(MTOA_SBD_MAPPING[_sbd_data['sbd_type']])
            subdiv_type_attr.SetMetadata('interpolation', 'constant')

        # print(stage.GetRootLayer().ExportToString())
        stage.GetRootLayer().Export(output_path)

        self.out_file_names.append(MTOA_OVER_NAME)
        self.log.info('Save mtoa override data : {}'.format(output_path))
        return True

    def _export_merge(self):
        stage = Usd.Stage.CreateInMemory()

        root_define = UsdGeom.Xform.Define(stage, "/ROOT")
        root_prim = stage.GetPrimAtPath("/ROOT")

        # Add base geom
        root_layer = stage.GetRootLayer()
        root_layer.subLayerPaths.append(r'./{}'.format(GEOM_BASE_NAME))

        if self.maya_var_data:
            for _, _data in self.maya_var_data.items():
                _var_name = _data['var_set_name']
                mod_var = root_define.GetPrim().GetVariantSets().AddVariantSet(_var_name)
                with mod_var.GetVariantEditContext():
                    for _var_path in _data['children_path']:
                        _key_name = _var_path.split('|')[-1]
                        _file_name = GEOM_VAR_NAME.format(_key_name)
                        _output_path = r'{}/{}'.format(self.output_dir, _file_name)
                        if not os.path.exists(_output_path):
                            continue

                        mod_var.AddVariant(_key_name)
                        mod_var.SetVariantSelection(_key_name)

                        with mod_var.GetVariantEditContext():
                            root_prim.GetReferences().SetReferences(
                                [Sdf.Reference(r'./{}'.format(_file_name))])
                # Set default key
                all_keys = [k.split('|')[-1] for k in _data['children_path']]
                all_keys.sort()
                mod_var.SetVariantSelection(all_keys[0])

        stage.SetDefaultPrim(root_prim)
        # print(stage.GetRootLayer().ExportToString())
        stage.GetRootLayer().Export(self.output_path)
        self.log.info('Save geom : {}'.format(self.output_path))

    def _load_plugin(self, plugins=[]):
        import maya.cmds as cmds

        for plugin_name in plugins:
            cmds.loadPlugin(plugin_name, quiet=True)

    def _export_split(self):
        import maya.cmds as cmds

        # === Copy base as all === #
        shutil.copy2(
            self.output_src, r'{}/{}'.format(self.output_dir, GEOM_ALL_NAME))
        self.out_file_names.append(GEOM_ALL_NAME)

        # === Split base === #
        # stage_base = Usd.Stage.Open(self.output_src)
        stage_base = utils.open_stage(self.output_src)
        for _del_maya_path in self.maya_var_data.keys():
            _del_usd_path = str(_del_maya_path.replace('|', '/'))
            stage_base.RemovePrim(_del_usd_path)
        stage_base.Export(self.output_base)
        self.out_file_names.append(GEOM_BASE_NAME)
        self.log.info('Save geom base: {}'.format(self.output_base))

        # === Split variant === #
        for _, _data in self.maya_var_data.items():
            for _maya_path in _data.get('children_path', []):
                _file_name = GEOM_VAR_NAME.format(_maya_path.split('|')[-1])
                _output_path = r'{}/{}'.format(self.output_dir, _file_name)
                cmds.select(_maya_path)
                self._export_item(_output_path)
                self.out_file_names.append(_file_name)
                self.log.info('Export variant usd: {}'.format(_output_path))

    def _get_extra_data(self):
        """
        Get varinat group and lod group
        :return: (dict)
        """
        from reveries.maya.usd import get_extra_data

        extra_data = get_extra_data(self.mod_maya_root)

        self.maya_var_data = extra_data.get('variant', {})
        self.maya_lod_data = extra_data.get('lod', {})

    def get_mesh_lights_in_maya(self):
        import maya.cmds as cmds

        mesh_lights = []
        all_obj = cmds.listRelatives('|ROOT', allDescendents=True, fullPath=True)
        mesh_light_shape = cmds.ls(all_obj, long=True, type="aiMeshLight") or []

        for _obj in mesh_light_shape:
            _parent = cmds.listRelatives(_obj, parent=True, fullPath=True)
            _mesh = cmds.listRelatives(_parent, parent=True)
            mesh_lights.append(_mesh[0])

        return tuple(mesh_lights)

    def _export_by_mtoa(self, output_path):
        import maya.cmds as cmds

        self._load_plugin(plugins=['mtoa'])
        import mtoa

        # Switch export_dag_name to transform, like merge shape
        mtoa.core.createOptions()
        cmds.setAttr("defaultArnoldRenderOptions.exportDagName", 1)

        # Running export
        cmds.arnoldExportAss(
            f=output_path, s=1,
            shadowLinks=0, mask=4329, lightLinks=0, fullPath=1,
            cam='perspShape',
            exportAllShadingGroups=0, expandProcedurals=0
        )

        # Reset hierarchy
        maya_mesh_light = self.get_mesh_lights_in_maya()
        delete_prims = []
        # stage = Usd.Stage.Open(output_path)
        stage = utils.open_stage(output_path)
        for prim in stage.TraverseAll():
            if not str(prim.GetPath()).startswith('/ROOT'):
                delete_prims.append(prim.GetPath())
            elif str(prim.GetPath()).endswith(maya_mesh_light):
                delete_prims.append(prim.GetPath())

        if delete_prims:
            for _prim in delete_prims:
                stage.RemovePrim(_prim)
        stage.Save()
        cmds.setAttr("defaultArnoldRenderOptions.exportDagName", 0)

    def _export_item(self, output_path):
        from reveries.maya.usd.maya_export import MayaUsdExporter

        if self.use_mtoa_plugin and \
                self.project.get('renderer') in ['arnold', 'karma']:
            self._export_by_mtoa(output_path)
        else:
            exporter = MayaUsdExporter(export_path=output_path)
            exporter.exportUVs = True
            exporter.mergeTransformAndShape = self.shape_merge
            exporter.animation = False
            exporter.export()

    def _export_src(self):
        import maya.cmds as cmds

        from reveries.maya import io, lib, capsule
        from reveries.maya.usd.maya_export import MayaUsdExporter

        # === Publish all mesh === #
        cmds.select('|ROOT')
        self._export_item(self.output_src)

        # === Check mod exists === #
        # stage = Usd.Stage.Open(self.output_src)
        stage = utils.open_stage(self.output_src)
        mod_usd_path = '/ROOT/MOD'
        if not stage.GetPrimAtPath(mod_usd_path):
            source_layer = stage.GetRootLayer()
            temp_layer = Sdf.Layer.CreateAnonymous()
            Sdf.CopySpec(source_layer, '/ROOT', temp_layer, '/temp')
            stage.RemovePrim('/ROOT')
            UsdGeom.Xform.Define(stage, mod_usd_path)
            Sdf.CopySpec(temp_layer, '/temp', source_layer, mod_usd_path)
            temp_layer.Clear()
        
        # Remove component tags
        delete_prims = []
        for prim in stage.TraverseAll():
            if prim.GetTypeName() not in ['GeomSubset']:
                continue
            if not prim.HasAttribute('familyName'):
                continue

            if prim.GetAttribute('familyName').Get() in ['componentTag']:
                delete_prims.append(prim.GetPath())
        for _prim in delete_prims:
            stage.RemovePrim(_prim)

        # Export 
        stage.Export(self.output_src)
        self.log.info('Export geom src: {}'.format(self.output_src))

    # @classmethod
    # def export(cls, output_path, publish=False, **kwargs):
    #     cls(output_path, publish=publish)
