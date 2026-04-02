import os
import re
import shutil
import logging
from pprint import pprint

from pxr import Usd, UsdGeom, UsdSkel, Sdf

from avalon import io

from ms.usd.util import get_asset_usd

from reveries.maya import lib, pipeline
from reveries.common import get_publish_files
from reveries.common.usd import utils

SKELDATA_SOURCE_NAME = r'skel_source.usd'
SKELDATA_NAME = r'skel_data.usd'
SKELDATA_ALL_NAME = r'skel_data_all.usd'
SKEL_VAR_NAME = 'skel_var_{}.usd'
SKEL_LOD_NAME = 'lod_{}_{}.usd'


def remove_ns(item_path):
    from reveries.maya import lib

    namespace = lib.get_ns(item_path).replace(":", "")
    new_path = item_path.replace("{}:".format(namespace), "")

    return new_path


class RigPrimSourceExporter(object):
    def __init__(self, out_dir, shape_merge=False):
        self.out_dir = out_dir
        self.shape_merge = shape_merge

        self.source_path = os.path.join(self.out_dir, SKELDATA_SOURCE_NAME)

        self._load_plugin()
        self._export_source()

    def _load_plugin(self):
        """
        Load usd plugin in current session
        """
        import maya.cmds as cmds
        plugins = ["pxrUsd", "pxrUsdPreviewSurface", "mayaUsdPlugin"]

        for plugin_name in plugins:
            try:
                cmds.loadPlugin(plugin_name, quiet=True)
            except:
                pass

    def _get_frame_in(self):
        _filter = {"type": "project"}
        project_data = io.find_one(_filter)
        frame_in = project_data.get("data", {}).get("edit_in", 101)

        return frame_in

    def _export_source(self):
        import maya.cmds as cmds

        skel = []
        skel_root = r'|ROOT|Group'

        # Check 'USD_typeName' attribute exists
        if not cmds.attributeQuery('USD_typeName', node=skel_root, ex=True):
            cmds.addAttr(skel_root, longName='USD_typeName', dt='string')
        cmds.setAttr(
            '{}.USD_typeName'.format(skel_root), 'SkelRoot', type='string')

        # Get deformation group
        children = cmds.listRelatives(
            skel_root,
            allDescendents=True, type="transform", fullPath=True
        )
        for child_name in children:
            if child_name.endswith("DeformationSystem"):
                skel.append(child_name)

        if cmds.objExists("MotionSystem"):  # controller group
            skel.append("MotionSystem")

        cmds.select(r'|ROOT')

        if cmds.objExists("ControlSet"):
            ctrls = cmds.sets('ControlSet', query=True)
            cmds.select(ctrls, add=True)

        # Do export
        cmds.mayaUSDExport(
            selection=True, file=self.source_path,
            frameRange=[self._get_frame_in(), self._get_frame_in()],
            filterTypes=[
                # 'nurbsCurve',
                'parentConstraint', 'scaleConstraint', 'pointConstraint',
                'orientConstraint', 'aimConstraint'
            ],
            exportSkels='explicit',
            exportSkin='explicit',
            exportBlendShapes=True,
            mergeTransformAndShape=self.shape_merge,
            exportUVs=0, exportDisplayColor=0,
            stripNamespaces=1, exportVisibility=1, eulerFilter=1, ign=1
        )

        cmds.select(cl=True)


class SkelDataExtractor(object):
    """
    Export point cache only.
    """

    def __init__(self, source_path=None):
        self.output_dir = os.path.dirname(source_path)
        self.source_path = source_path
        self.save_path = os.path.join(self.output_dir, SKELDATA_NAME)

        self.del_attrs = [
            'extent', 'material:binding',
            'faceVertexCounts', 'faceVertexIndices', 'doubleSided',
            'normals', 'points',
            # 'skel:animationSource',  # commit it to fix joint size

            'indices', 'elementType', 'familyName',
            'primvars:SculptFreezeColorTemp',
            'primvars:SculptFreezeColorTemp:indices',
            'primvars:SculptMaskColorTemp',
            'primvars:SculptMaskColorTemp:indices',
            # 'blendShapeWeights'
        ]

        self.del_timeSamples = [
            'xformOp:translate', 'xformOp:rotateXYZ', 'xformOp:scale'
        ]

        self.del_prims = [
            'Material', 'GeomSubset', 'Scope',
            # 'NurbsCurves'
        ]  # 'SkelAnimation'
        self.skip_prims = ['BlendShape', 'BasisCurves', 'NurbsCurves']
        self.maya_geo_path = '|ROOT|Group|Geometry'

        self.log = logging.getLogger('SkelDataExporter')

        # variant args
        self.maya_var_data = {}
        self.var_files = {}

        # lod args
        self.lod_data = {}
        self.lod_files = {}

        self._export()

        # self.process_add()

    def _create_prim(self, prim_path, stage):
        _num = 2
        split_num = prim_path.count('/') + _num
        for _ in prim_path.split('/'):
            if split_num == _num:
                break
            _m = '/'.join(prim_path.split('/')[:_num])
            _num += 1
            UsdGeom.Xform.Define(stage, _m)

    def _set_over_prim(self, prim):
        prim.SetSpecifier(Sdf.SpecifierOver)
        prim.SetTypeName('')

    def _reset_model_hierarchy(self, stage):
        reset_model_grp = []
        for prim in stage.TraverseAll():
            prim_path = str(prim.GetPath())
            if re.search(r"Geometry.*/ROOT$", prim_path):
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

        return stage

    def _check_mod_path(self, input_path):
        input_path = remove_ns(input_path)
        if '|ROOT|MOD' in input_path:
            return input_path

        new_path, n = re.subn(r'(Geometry.*\|ROOT)', r'\1|MOD', input_path)
        if not n:
            return None

        return new_path

    def _get_variant_data(self, extra_data):
        """
        Get variant group maya path
        :return: (list)
            e.g ['|ROOT|Group|Geometry|modelDefault|ROOT|MOD|ManB|clothes_grp|tshit_grp']
        """
        import maya.cmds as cmds

        self.maya_var_data = extra_data.get('variant', {})

        variant_item_path = []
        for _, _data in self.maya_var_data.items():
            # Check MOD exists
            for _item_path in _data.get('children_path', []):
                _new_path = self._check_mod_path(_item_path)
                if _new_path:
                    variant_item_path.append(_new_path)

        return variant_item_path

    def _export(self):
        from reveries.common import get_fps
        from reveries.common.usd.utils import get_UpAxis
        from reveries.maya.usd import get_extra_data
        from reveries.maya.utils import get_model_reference_group

        _, invalid_group = get_model_reference_group()
        extra_data = get_extra_data(self.maya_geo_path)
        variant_item_path = self._get_variant_data(extra_data)
        self.lod_data = extra_data.get('lod', {})

        stage = Usd.Stage.Open(self.source_path)
        stage = self._reset_model_hierarchy(stage)

        delete_prims = []
        for prim in stage.TraverseAll():
            if prim.GetTypeName() in self.skip_prims:
                continue

            if prim.GetTypeName() in self.del_prims:
                delete_prims.append(prim.GetPath())

            if str(prim.GetPath()).replace("/", "|") in invalid_group:
                delete_prims.append(prim.GetPath())

            if str(prim.GetName()).endswith((
                    'DeformationSystem', 'MotionSystem', 'hide_grp'
            )):
                xform = UsdGeom.Xform(prim)
                over_vis = xform.CreateVisibilityAttr()
                over_vis.Set("invisible")

            if str(prim.GetName()).endswith("Controller"):
                delete_prims.append(prim.GetPath())

            if prim.HasAttribute('xformOpOrder'):
                source_value = prim.GetAttribute('xformOpOrder').Get() or []
                if '!resetXformStack!' in source_value:
                    prim.RemoveProperty('xformOpOrder')

            # self._check_time_samples(prim)

            for attr in self.del_attrs:
                prim.RemoveProperty(attr)
            
            # self._check_blendshape(prim)

            if str(prim.GetPath()) in variant_item_path:
                xform = UsdGeom.Xform(prim)
                over_vis = xform.CreateVisibilityAttr()
                over_vis.Set("inherited")

        if delete_prims:
            for _prim in delete_prims:
                stage.RemovePrim(_prim)

        # Set fps and axis
        stage.SetFramesPerSecond(get_fps())
        stage.SetTimeCodesPerSecond(get_fps())
        UsdGeom.SetStageUpAxis(stage, get_UpAxis(host="Maya"))

        stage.Export(self.save_path)
        self.log.info("Export to: {}\n".format(self.save_path))

        if not self.lod_data and not self.maya_var_data:
            return

        shutil.copy2(
            self.save_path,
            r'{}/{}'.format(self.output_dir, SKELDATA_ALL_NAME)
        )

        # === Handle lod === #
        if self.lod_data:
            self._split_lod()

        # === Handle variant === #
        if self.maya_var_data:
            self._split_variant()

    def _split_lod(self):

        # Update skel_data.usd
        data_stage = utils.open_stage(self.save_path)
        source_layer = data_stage.GetRootLayer()
        lod_prim_path = []

        for maya_lod_grp, _lod_data in self.lod_data.items():

            usd_lod_grp = maya_lod_grp.replace('|', '/')

            prim = data_stage.GetPrimAtPath(usd_lod_grp)
            child_prims = prim.GetChildren()
            lod_prim_path.append(usd_lod_grp)

            lod_name = _lod_data['var_set_name']
            _is_reference = _lod_data.get('is_reference', False)

            # for _child in prim.GetChildren():
            for _maya_lod_path in _lod_data['children_path']:
                for _child_prim in child_prims:
                    usd_child_name = _child_prim.GetName()
                    if _maya_lod_path.endswith(usd_child_name):
                        _child_prim_path = str(_child_prim.GetPath())
                        break
                else:
                    continue

                new_stage = Usd.Stage.CreateInMemory()
                new_layer = new_stage.GetRootLayer()

                if any(_key in _child_prim.GetName().lower() for _key in ['low']):
                    lod_key = 'low'
                elif any(_key in _child_prim.GetName().lower() for _key in ['mid', 'middle']):
                    lod_key = 'mid'
                else:
                    lod_key = 'high'

                temp_layer = Sdf.Layer.CreateAnonymous()
                Sdf.CopySpec(source_layer, _child_prim_path, temp_layer, '/temp')

                self._create_prim(_child_prim_path, new_stage)
                Sdf.CopySpec(temp_layer, '/temp', new_layer, _child_prim_path)
                temp_layer.Clear()

                mod_root_prim = new_stage.GetPrimAtPath(
                    r'{}/ROOT'.format(_child_prim_path))
                new_child_prim = new_stage.GetPrimAtPath(_child_prim_path)

                # delete vis attribute
                if new_child_prim.HasAttribute('visibility'):
                    new_child_prim.RemoveProperty('visibility')

                # === Add model usd === #
                if _is_reference:
                    asset_usd_path = self._get_asset_usd(_maya_lod_path)
                else:
                    asset_usd_path = self._get_asset_usd(_maya_lod_path)

                if not os.path.exists(asset_usd_path):
                    self.log.info(
                        '-- !! -- Not found asset usd file.\n'
                        'maya object path = {}'.format(_maya_lod_path)
                    )
                    continue

                # Set assetPrim.usd
                mod_root_prim.GetReferences().SetReferences(
                    [Sdf.Reference(asset_usd_path)])

                # Set modelVariant and switchLOD
                lod_info = self._get_model_variant_info(_maya_lod_path)
                mod_key = lod_info.split(':')[0]
                mod_lod = lod_info.split(':')[1]

                mv = mod_root_prim.GetVariantSet("modelVariant")
                mv.SetVariantSelection(mod_key)
                lodv = mod_root_prim.GetVariantSet("switchLOD")
                lodv.SetVariantSelection(mod_lod)

                #
                # new_stage.OverridePrim('/ROOT/Group/Geometry')
                for _prim_path in ['/ROOT/Group/Geometry', '/ROOT/Group', '/ROOT']:
                    prim = new_stage.GetPrimAtPath(_prim_path)
                    self._set_over_prim(prim)

                # === Save as usd === #
                _file_name = SKEL_LOD_NAME.format(lod_name, lod_key)
                _output_path = r'{}/lod_{}/{}'.format(
                    self.output_dir, lod_name, _file_name)
                new_stage.GetRootLayer().Export(_output_path)

                self.lod_files.setdefault(lod_name, dict()).setdefault(lod_key, _file_name)

                self.log.info('Save lod to : {}\n'.format(_output_path))

        for _prim in lod_prim_path:
            data_stage.RemovePrim(_prim)

        data_stage.Save()
        self.log.info("Export lod data usd to: {}\n".format(self.save_path))

    def _split_variant(self):
        import maya.cmds as cmds

        stage = Usd.Stage.Open(self.save_path)
        source_layer = stage.GetRootLayer()

        rm_prim_path = []

        for _, _data in self.maya_var_data.items():
            _is_reference = _data.get('is_reference', False)
            _var_set_name = _data['var_set_name']
            self.var_files.setdefault(_var_set_name, dict())

            for _var_maya_path_ns in _data['children_path']:

                _var_maya_path = remove_ns(_var_maya_path_ns)
                self.log.info('var_maya_path = {}'.format(_var_maya_path))

                _key_name = _var_maya_path.split('|')[-1]
                _file_name = SKEL_VAR_NAME.format(_key_name)
                _output_path = r'{}/var_{}/{}'.format(self.output_dir, _var_set_name, _file_name)

                self.var_files[_var_set_name].setdefault(_key_name, _file_name)

                if _is_reference:
                    _new_path = self._check_mod_path(_var_maya_path)
                    if not _new_path:
                        raise ValueError('No mod path for this maya path: {}'.format(_var_maya_path))

                    _var_usd_path = _new_path.replace('|', '/')
                else:
                    children = cmds.listRelatives(
                        _var_maya_path, allDescendents=True,
                        type="transform", fullPath=True
                    )

                    for _child in children:
                        if re.search(r"Geometry.*\|ROOT$", _child):
                            _var_maya_path_ns = _child
                            _new_path = self._check_mod_path(_child)
                            if not _new_path:
                                raise ValueError('No mod path for this maya path: {}'.format(_child))

                            _var_usd_path = _new_path.replace('|', '/')
                            break
                    else:
                        continue
                # '/ROOT/Group/Geometry/modelDefault/ROOT/MOD/ManB/clothes_grp/tshit_grp'
                self.log.info('var_usd_path = {}'.format(_var_usd_path))

                new_stage = Usd.Stage.CreateInMemory()
                new_layer = new_stage.GetRootLayer()

                temp_layer = Sdf.Layer.CreateAnonymous()
                Sdf.CopySpec(source_layer, _var_usd_path, temp_layer, '/temp')

                new_stage.OverridePrim(_var_usd_path)
                Sdf.CopySpec(temp_layer, '/temp', new_layer, _var_usd_path)
                temp_layer.Clear()
                rm_prim_path.append(_var_usd_path)

                # Add model usd
                mod_root_match = re.search(r".*Geometry.*/ROOT", _var_usd_path)
                if not mod_root_match:
                    raise ValueError('No Geometry ROOT find in _var_usd_path: {}'.format(_var_usd_path))

                mod_root_path = mod_root_match.group()
                mod_root_prim = new_stage.GetPrimAtPath(mod_root_path)

                if _is_reference:
                    asset_usd_path = self._get_asset_usd(_var_maya_path_ns)
                else:
                    asset_usd_path = self._get_asset_usd(_var_maya_path_ns)

                if not os.path.exists(asset_usd_path):
                    self.log.info(
                        '-- !! -- Not found asset usd file.\n'
                        'maya object path = {}'.format(_var_maya_path_ns)
                    )
                    continue

                # Set assetPrim.usd
                mod_root_prim.GetReferences().SetReferences(
                    [Sdf.Reference(asset_usd_path)])

                # Set variant key
                if _is_reference:
                    mv = mod_root_prim.GetVariantSet(_var_set_name)
                    mv.SetVariantSelection(_key_name)

                # Set modelVariant and switchLOD
                lod_info = self._get_model_variant_info(_var_maya_path_ns)
                mod_key = lod_info.split(':')[0]
                mod_lod = lod_info.split(':')[1]

                mv = mod_root_prim.GetVariantSet("modelVariant")
                mv.SetVariantSelection(mod_key)
                lodv = mod_root_prim.GetVariantSet("switchLOD")
                lodv.SetVariantSelection(mod_lod)

                # Save as usd
                new_stage.GetRootLayer().Export(_output_path)
                self.log.info('Save geom : {}\n'.format(_output_path))

        for _prim in rm_prim_path:
            stage.RemovePrim(_prim)

        stage.Save()
        self.log.info("Export variant usd to: {}\n".format(self.save_path))

    def _get_model_variant_info(self, object):
        import maya.cmds as cmds

        ns = object.split('|')[-1].split(":")[0]
        container = pipeline.get_container_from_namespace(ns)
        subset_id = cmds.getAttr("{}.subsetId".format(container))
        subset = io.find_one({'_id': io.ObjectId(subset_id)})

        lod_info = subset['data'].get('lod', {}).get('info')
        if lod_info:
            return lod_info

        return '{}:high'.format(subset['name'])

    def _get_asset_usd(self, object):
        import maya.cmds as cmds

        ns = object.split('|')[-1].split(":")[0]
        container = pipeline.get_container_from_namespace(ns)
        asset_id = cmds.getAttr("{}.assetId".format(container))
        asset_prim_file = get_asset_usd(asset_id=asset_id)
        return asset_prim_file

    def _check_time_samples(self, prim):
        for _attr in self.del_timeSamples:
            time_sample = prim.GetAttribute(_attr).GetTimeSamples()
            if time_sample:
                prim.RemoveProperty(_attr)
                prim.RemoveProperty("xformOpOrder")

    def _check_blendshape(self, prim):
        attr_dict = {
            "skel:jointIndices": {
                "attr_type": Sdf.ValueTypeNames.IntArray
            },
            "skel:jointWeights": {
                "attr_type": Sdf.ValueTypeNames.FloatArray
            },
        }
        # Set jointIndices/jointWeights
        mesh = UsdGeom.Mesh(prim)
        has_skel_data = mesh.GetPrimvar("skel:jointWeights").HasValue()
        has_blendshape_data = prim.GetAttribute("skel:blendShapes").HasValue()

        if has_blendshape_data and not has_skel_data:
            for attr_name, attr_data in attr_dict.items():
                uv_indices = mesh.CreatePrimvar(
                    attr_name, attr_data["attr_type"]
                )
                uv_indices.Set([0])

    def _set_vis_value(self, mesh, new_mesh):
        vis = mesh.GetVisibilityAttr()

        if vis.GetTimeSamples():
            over_vis = new_mesh.CreateVisibilityAttr()

            for time_sample in vis.GetTimeSamples():
                over_vis.Set(
                    vis.Get(time_sample),
                    time=Usd.TimeCode(time_sample)
                )
        else:
            source_value = vis.Get()

            if source_value == "invisible":
                over_vis = new_mesh.CreateVisibilityAttr()
                over_vis.Set(source_value)

    def process_add(self):
        self.source_stage = Usd.Stage.Open(self.source_path)
        self.new_stage = Usd.Stage.CreateInMemory()

        for prim in self.source_stage.Traverse():
            has_skeleton_data = False
            # self.log.info(prim.GetPath())

            if prim.GetTypeName() == 'Mesh' and prim.IsActive():
                mesh = UsdGeom.Mesh(prim)

                # Create primitive
                prim_path = str(prim.GetPath())
                UsdGeom.Mesh.Define(self.new_stage, prim_path)
                new_mesh_prim = self.new_stage.GetPrimAtPath(prim_path)
                new_mesh = UsdGeom.Mesh(new_mesh_prim)

                # Set AppliedSchemas
                api_schemas = prim.GetAppliedSchemas()
                for _api in api_schemas:
                    new_mesh_prim.AddAppliedSchema(_api)

                if mesh.HasPrimvar("skel:jointWeights"):
                    self.log.info("Has joint attribute")
                    has_skeleton_data = self._set_skel_data(
                        mesh, new_mesh, prim, new_mesh_prim)

                # Set blendshape attribute
                if prim.HasAttribute("skel:blendShapes"):
                    self.log.info("Has blendshape attribute.")
                    self._set_blendshape_data(mesh, new_mesh, prim, new_mesh_prim, has_skeleton_data)

                self._set_vis_value(mesh, new_mesh)

            if prim.GetTypeName() == 'Xform' and prim.IsActive():
                xform = UsdGeom.Xform(prim)

                prim_path = str(prim.GetPath())
                over_xform = UsdGeom.Xform.Define(self.new_stage, prim_path)
                over_xform_prim = self.new_stage.GetPrimAtPath(prim_path)

                prim_path_item = prim_path.split("/")
                if len(prim_path_item) > 4:
                    if prim_path.split("/")[-2] == "Geometry" or prim_path.split("/")[-3] == "Geometry":
                        self.log.info("Export ts: {}".format(prim_path))
                        set_result = False
                        xform_order = xform.GetXformOpOrderAttr()

                        attrs_name = [
                            "xformOp:translate",
                            "xformOp:rotateXYZ",
                            "xformOp:scale",
                            "xformOp:translate:pivot"
                        ]
                        for attr_name in attrs_name:
                            if prim.HasAttribute(attr_name):
                                value = prim.GetAttribute(attr_name).Get()

                                if value:
                                    attr = over_xform_prim.CreateAttribute(
                                        attr_name, Sdf.ValueTypeNames.Float3)
                                    attr.Set(value)
                                    attr.SetCustom(False)
                                    set_result = True

                        if set_result:
                            order_value = xform_order.Get()
                            if order_value:
                                over_xform_order = over_xform.GetXformOpOrderAttr()
                                over_xform_order.Clear()
                                over_xform_order.Set(xform_order.Get())

                self._set_vis_value(xform, over_xform)

            if prim.GetTypeName() == 'SkelRoot' and prim.IsActive():
                prim_path = str(prim.GetPath())
                UsdSkel.Root.Define(self.new_stage, prim_path)
                over_xform_prim = self.new_stage.GetPrimAtPath(prim_path)
                over_xform = UsdGeom.Xform(over_xform_prim)

            if prim.GetTypeName() == 'BlendShape' and prim.IsActive():
                prim_path = str(prim.GetPath())
                UsdSkel.BlendShape.Define(self.new_stage, prim_path)
                bs_prim = self.new_stage.GetPrimAtPath(prim_path)
                # xform = UsdGeom.Xform(bs_prim)

                attr_dict = {
                    "normalOffsets": {
                        "attr_type": Sdf.ValueTypeNames.Vector3fArray
                    },
                    "offsets": {
                        "attr_type": Sdf.ValueTypeNames.Vector3fArray
                    },
                    "pointIndices": {
                        "attr_type": Sdf.ValueTypeNames.IntArray
                    }
                }
                for attr_name, attr_data in attr_dict.items():
                    if prim.HasAttribute(attr_name):
                        value = prim.GetAttribute(attr_name).Get()
                        if value:
                            attr = bs_prim.CreateAttribute(
                                attr_name, attr_data["attr_type"])
                            attr.Set(value)

        self.log.info("Export to: {}".format(self.save_path))
        self.new_stage.Export(self.save_path)
        # self.new_stage.GetRootLayer().ExportToString()

    def _set_skel_data(self, mesh, new_mesh, prim, new_mesh_prim):
        has_skeleton_data = False
        attr_dict = {
            "skel:jointIndices": {
                "attr_type": Sdf.ValueTypeNames.IntArray
            },
            "skel:jointWeights": {
                "attr_type": Sdf.ValueTypeNames.FloatArray
            },
        }
        # Set jointIndices/jointWeights
        for attr_name, attr_data in attr_dict.items():
            primvar = mesh.GetPrimvar(attr_name)
            if primvar:
                value = primvar.Get()
                if value:
                    uv_indices = new_mesh.CreatePrimvar(
                        attr_name, attr_data["attr_type"],
                        elementSize=primvar.GetElementSize(),
                        interpolation=primvar.GetInterpolation()
                    )
                    uv_indices.Set(value)
                    has_skeleton_data = True
        #
        attr_name = "skel:geomBindTransform"
        if mesh.HasPrimvar(attr_name):
            value = mesh.GetPrimvar(attr_name).Get()
            if value:
                uv_indices = new_mesh.CreatePrimvar(
                    attr_name, Sdf.ValueTypeNames.Matrix4d
                )
                uv_indices.Set(value)
        #
        attr_name = "skel:joints"
        if prim.HasAttribute(attr_name):
            value = prim.GetAttribute(attr_name).Get()
            if value:
                attr = new_mesh_prim.CreateAttribute(
                    attr_name, Sdf.ValueTypeNames.TokenArray)
                attr.Set(value)

        # Add relationship
        attr_name = "skel:skeleton"
        rel_source = prim.GetRelationship(attr_name)
        if rel_source.HasAuthoredTargets():
            value_obj = rel_source.GetTargets()[0]
            value = value_obj.pathString
            rel_over = new_mesh_prim.CreateRelationship(attr_name)
            rel_over.AddTarget(value)

        return has_skeleton_data

    def _set_blendshape_data(self, mesh, new_mesh, prim, new_mesh_prim, has_skeleton_data):
        has_blendshape_data = False
        attr_name = "skel:blendShapes"
        if prim.HasAttribute(attr_name):
            value = prim.GetAttribute(attr_name).Get()
            if value:
                attr = new_mesh_prim.CreateAttribute(
                    attr_name, Sdf.ValueTypeNames.TokenArray)
                attr.Set(value)
                has_blendshape_data = True

        attr_name = "skel:blendShapeTargets"
        rel_source = prim.GetRelationship(attr_name)
        if rel_source.HasAuthoredTargets():
            rel_over = new_mesh_prim.CreateRelationship(attr_name)
            value_obj = rel_source.GetTargets()
            for _obj in value_obj:
                value = _obj.pathString
                rel_over.AddTarget(value)

        if not has_skeleton_data and has_blendshape_data:
            attr_dict = {
                "skel:jointIndices": {
                    "attr_type": Sdf.ValueTypeNames.IntArray
                },
                "skel:jointWeights": {
                    "attr_type": Sdf.ValueTypeNames.FloatArray
                },
            }
            for attr_name, attr_data in attr_dict.items():
                uv_indices = new_mesh.CreatePrimvar(
                    attr_name, attr_data["attr_type"]
                )
                uv_indices.Set([0])


def export(out_dir, shape_merge=True):
    if not os.path.isdir(out_dir):
        os.makedirs(out_dir)

    # Export source
    exporter = RigPrimSourceExporter(out_dir=out_dir, shape_merge=shape_merge)

    # Export skeleton usd
    source_path = exporter.source_path
    SkelDataExtractor(source_path=source_path)
