import os
import re
import json
import uuid

from avalon import io

from pxr import Usd, UsdGeom, Sdf
from reveries.maya.usd import ctrl_export

SKELCACHE_SOURCE_NAME = 'sc_source.usd'
SKELCACHE_NAME = 'sc_data_{file_uuid}.usd'
SKELCACHEPRIM_NAME = 'sc_prim_{file_uuid}.usda'
OVERRIDE_MESHES_NAME = 'sc_override_meshes.usd'
SKELCACHEPRIM_ALL_GEOM_NAME = 'sc_all_geom_prim.usd'

CTL_NAME = ctrl_export.CTL_FILE
CTL_GRP_NAME = ctrl_export.CTL_GRP_NAME


class SkeleCacheSourceExporter(object):
    def __init__(self, out_dir, root_node, frame_range=[], shape_merge=True,
                 root_usd_path=None, **kwargs):
        self.frame_range = frame_range
        self.out_dir = out_dir
        self.shape_merge = shape_merge
        self.root_node = root_node
        self.root_usd_path = root_usd_path
        self.geometry_path = ""
        self.override_mesh = []

        self.frame_step = kwargs.get('frame_step', 1.0)
        self.frame_sample = kwargs.get('frame_sample', 0.0)
        
        self.variant_data = {}
        self.lod_grp = []

        self.source_path = os.path.join(self.out_dir, SKELCACHE_SOURCE_NAME)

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

    def _export_source(self):
        import maya.cmds as cmds

        children = cmds.listRelatives(
            self.root_node,
            allDescendents=True, type="transform", fullPath=True
        )
        skel = []

        for child_name in children:
            if child_name.endswith("Geometry"):
                self.geometry_path = child_name
            if child_name.endswith("DeformationSystem"):
                skel.append(child_name)
            if cmds.attributeQuery('USD_typeName', node=child_name, ex=True):
                skel.append(child_name)

            if cmds.attributeQuery('override_mesh', node=child_name, ex=True):
                if cmds.getAttr("{}.override_mesh".format(child_name)):
                    self.override_mesh.append(child_name)

            if cmds.attributeQuery('USD_variantName', node=child_name, ex=True):
                _var_set_name = cmds.getAttr("{}.USD_variantName".format(child_name))
                if _var_set_name:
                    short_name = child_name.split(':')[-1]
                    self.variant_data.setdefault('groups', list()).append(short_name)
                    for _var_ch in cmds.listRelatives(child_name):
                        if cmds.getAttr('{}.v'.format(_var_ch)):
                            self.variant_data.setdefault('data', dict()).setdefault(short_name, dict()).update({
                                'set_name': _var_set_name,
                                'key': _var_ch.split(':')[-1]
                            })

            if cmds.attributeQuery('USD_switchLOD', node=child_name, ex=True):
                if cmds.getAttr("{}.USD_switchLOD".format(child_name)):
                    self.lod_grp.append(child_name.split(':')[-1])

        # Copy controller
        ctrl_export.CtrlDataExporter.copy_ctrl(self.root_node)

        cmds.select(self.root_node)
        cmds.select(CTL_GRP_NAME, add=True)

        cmds.mayaUSDExport(
            selection=True,
            frameRange=self.frame_range,
            file=self.source_path,
            stripNamespaces=1,
            exportBlendShapes=True,
            exportSkels="explicit",
            exportSkin="explicit",
            filterTypes=[
                # 'nurbsCurve',
                'parentConstraint', 'scaleConstraint', 'pointConstraint',
                'orientConstraint', 'aimConstraint'
            ],
            exportVisibility=1, eulerFilter=1,
            mergeTransformAndShape=self.shape_merge,
            exportDisplayColor=0, ign=1,
            exportInstances=False,
            frameStride=self.frame_step,
            frameSample=self.frame_sample
        )

        if cmds.objExists(CTL_GRP_NAME):
            cmds.delete(CTL_GRP_NAME)
            
        cmds.select(cl=True)


class SkelDataExtractor(object):
    """
    Export point cache only.
    """
    def __init__(
            self,
            source_path=None, root_usd_path=None, rig_subset_id=None, **kwargs
    ):
        self.file_uuid = kwargs.get('file_uuid') or \
            str(uuid.uuid4()).replace('-', '')[:5]
        self.file_name = kwargs.get('file_name') or \
            SKELCACHE_NAME.format(file_uuid=self.file_uuid)

        self.rig_subset_id = rig_subset_id
        self.root_usd_path = root_usd_path  # '/rigDefault/ROOT'
        self.source_path = source_path
        self.save_path = os.path.join(
            os.path.dirname(source_path), self.file_name
        )
        self.variant_data = kwargs.get('variant_data', [])
        self.lod_grp = kwargs.get('lod_grp', [])
        # self.override_mesh = override_mesh

        self.start_frame, self.end_frame = kwargs.get('frame_range', ['', ''])

        self.del_attrs = [
            'extent', 'material:binding',
            'primvars:map1:indices', 'primvars:map1',
            'faceVertexCounts', 'faceVertexIndices', 'doubleSided',
            'normals', 'points',
            'skel:joints', 'skel:blendShapes', 'skel:blendShapeTargets',
            'skel:skeleton', 'subdivisionScheme',
            'primvars:skel:jointIndices', 'primvars:skel:jointWeights',
            'primvars:st', 'primvars:st:indices',
            'primvars:skel:geomBindTransform', '',
            #
            'restTransforms', 'xformOp:translate:pivot', 'xformOpOrder',
            'blendShapes',
            #
            'primvars:UVChannel_1:indices', 'primvars:UVChannel_1',
            'primvars:SculptMaskColorTemp:indices', 'primvars:SculptMaskColorTemp',
            'primvars:SculptFreezeColorTemp:indices', 'primvars:SculptFreezeColorTemp'
        ]

        self.del_prims = [
            'Material', 'BlendShape', 'GeomSubset'
        ]

        # self._export_override()
        self._export_del_attr()
        self._export_ctl()

    def _export_ctl(self):
        ctrl_export.CtrlDataExporter.split_ctl_data(
            self.source_path, os.path.dirname(self.source_path), 
            start_frame=self.start_frame, 
            end_frame=self.end_frame,
            file_uuid=self.file_uuid
        )

    def __get_rig_pub_data(self):
        from reveries.common import get_publish_files

        # Get data from skeleton publish folder
        rig_data = io.find_one({"_id": io.ObjectId(self.rig_subset_id)})

        _filter = {
            "name": "{}Prim".format(rig_data["name"]),
            "parent": rig_data["parent"]
        }
        rig_prim_data = io.find_one(_filter)

        model_subset_json = get_publish_files.get_files(
            rig_prim_data["_id"], key='modelDataFileName').get("USD", "")

        with open(model_subset_json, "r") as file:
            _pub_data = json.load(file)

        return _pub_data.get("invalid_group", [])

    def __reset_model_hierarchy(self, stage):
        reset_model_grp = []
        for prim in stage.TraverseAll():
            prim_path = str(prim.GetPath())
            if re.search(r"Geometry.*ROOT$", prim_path):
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

    def _export_del_attr(self):
        from reveries.common import get_fps
        from reveries.common.usd.utils import get_UpAxis

        def remove_unused_prim():
            # root_usd_path = '/rigDefault/ROOT'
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

                if stage.GetPrimAtPath('/{}'.format(CTL_GRP_NAME)):
                    stage.RemovePrim('/{}'.format(CTL_GRP_NAME))
            except Exception as e:
                print(e)

        invalid_group = self.__get_rig_pub_data()

        stage = Usd.Stage.Open(self.source_path)
        layer = stage.GetRootLayer()

        # Remove rigDefault primitive
        if not stage.GetDefaultPrim():
            remove_unused_prim()
        elif stage.GetDefaultPrim().GetName() != "ROOT":
            remove_unused_prim()

        # Add MOD primitive
        stage = self.__reset_model_hierarchy(stage)

        # Remove unnecessary primitive and attribute
        delete_prims = []
        for prim in stage.TraverseAll():
            if prim.GetTypeName() in ['BasisCurves', 'NurbsCurves']:
                continue

            if prim.GetTypeName() in self.del_prims:
                delete_prims.append(prim.GetPath())

            if str(prim.GetPath()).replace("/", "|") in invalid_group:
                delete_prims.append(prim.GetPath())

            # if prim.GetName() in [
            #     "DeformationSystem", 
            #     "MotionSystem"
            # ]:
            #     xform = UsdGeom.Xform(prim)
            #     over_vis = xform.CreateVisibilityAttr()
            #     over_vis.Set("invisible")

            parent_prim = prim.GetParent()
            if parent_prim.GetName() in \
                    self.lod_grp + self.variant_data.get('groups', []):
                xform = UsdGeom.Xform(prim)
                over_vis = xform.CreateVisibilityAttr()
                over_vis.Set("inherited")

            for attr in self.del_attrs:
                if 'DeformationSystem' in str(prim.GetPath()):
                    continue
                # if 'MotionSystem' in str(prim.GetPath()):
                #     continue
                prim.RemoveProperty(attr)
            
            prim_path = str(prim.GetPath())
            if "/Geometry" in prim_path:
                over_prim = stage.OverridePrim(prim_path)
                if prim.GetTypeName() == 'Xform':
                    xform = UsdGeom.Xform(prim)
                    src_aa = UsdGeom.Xform(over_prim)
                    self._set_vis_value(xform, src_aa)
                    
                elif prim.GetTypeName() == 'Mesh' and prim.IsActive():
                    mesh = UsdGeom.Mesh(prim)
                    src_aa = UsdGeom.Mesh(over_prim)
                    self._set_vis_value(mesh, src_aa)

        if delete_prims:
            for _prim in delete_prims:
                stage.RemovePrim(_prim)

        group_prim = stage.GetPrimAtPath('/ROOT/Group')
        if group_prim:
            for _child in group_prim.GetChildren():
                if _child.GetName() not in [
                        "Geometry"
                    ]:
                        xform = UsdGeom.Xform(_child)
                        over_vis = xform.CreateVisibilityAttr()
                        over_vis.Set("invisible")
        
        # Stage setting
        root_prim = stage.GetPrimAtPath('/ROOT')

        stage.SetDefaultPrim(root_prim)

        stage.SetFramesPerSecond(get_fps())
        stage.SetTimeCodesPerSecond(get_fps())
        UsdGeom.SetStageUpAxis(stage, get_UpAxis(host="Maya"))

        # print(stage.GetRootLayer().ExportToString())
        stage.GetRootLayer().Export(self.save_path)

    def _export_override(self):
        from reveries.common import get_fps
        from reveries.common.usd.utils import get_UpAxis

        self.source_stage = Usd.Stage.Open(self.source_path)
        source_layer = self.source_stage.GetRootLayer()

        self.override_stage = Usd.Stage.CreateInMemory()
        over_layer = self.override_stage.GetRootLayer()

        # Remove rigDefault primitive
        if self.source_stage.GetDefaultPrim().GetName() != "ROOT":

            # root_usd_path = '/rigDefault/ROOT'
            destination_path = '/ROOT'

            temp_layer = Sdf.Layer.CreateAnonymous()
            Sdf.CopySpec(source_layer, self.root_usd_path, temp_layer, '/temp')
            self.source_stage.RemovePrim(self.root_usd_path)
            UsdGeom.Xform.Define(self.source_stage, destination_path)
            Sdf.CopySpec(temp_layer, '/temp', source_layer, destination_path)
            temp_layer.Clear()

        try:
            del_prim = "/{}".format(self.root_usd_path.split("/")[1])
            self.source_stage.RemovePrim(del_prim)
        except Exception as e:
            print(e)

        # Create override stage
        for prim in self.source_stage.Traverse():
            # print prim, prim.GetTypeName(), prim.IsActive()
            # print prim.GetPath()

            # if prim.GetTypeName() == 'Mesh' and prim.IsActive():
            #     # print prim
            #     mesh = UsdGeom.Mesh(prim)
            #     points = mesh.GetPointsAttr()
            #
            #     prim_path = self._check_prim_path(prim)
            #
            #     over_mesh_prim = self.override_stage.OverridePrim(prim_path)
            #     over_mesh = UsdGeom.Mesh(over_mesh_prim)
            #     over_points = over_mesh.CreatePointsAttr()
            #
            #     for time_sample in points.GetTimeSamples():
            #         over_points.Set(
            #             points.Get(time_sample),
            #             time=Usd.TimeCode(time_sample)
            #         )
            #
            #     self._set_vis_value(mesh, over_mesh)
            prim_path = str(prim.GetPath())
            if "/Geometry" not in prim_path:
                continue

            if prim.GetTypeName() == 'Xform' and prim.IsActive():
                xform = UsdGeom.Xform(prim)
                # prim_path = self._check_prim_path(prim)
                over_xform_prim = self.override_stage.OverridePrim(prim_path)
                over_xform = UsdGeom.Xform(over_xform_prim)

                if xform.GetTimeSamples():
                    xform_order = xform.GetXformOpOrderAttr()

                    # over_xform = UsdGeom.Xform(over_xform_prim)

                    xform_op_names = []
                    for op in xform.GetOrderedXformOps():
                        if op.GetTimeSamples():
                            op_type = op.GetOpType()
                            op_name = op.GetName()

                            if op_type not in xform_op_names:
                                over_op = over_xform.AddXformOp(op_type)
                                for time_sample in op.GetTimeSamples():
                                    over_op.Set(
                                        op.Get(time_sample),
                                        time=Usd.TimeCode(time_sample)
                                    )
                                xform_op_names.append(op_type)
                            else:
                                print('Note: skip {}, type is {}, in {}.'.
                                      format(op_name, op_type, prim_path))

                    over_xform_order = over_xform.GetXformOpOrderAttr()
                    over_xform_order.Clear()
                    over_xform_order.Set(xform_order.Get())

                self._set_vis_value(xform, over_xform)

            if prim.GetTypeName() == 'Skeleton' and prim.IsActive():

                self.copy_layer(
                    self.override_stage, over_layer, source_layer, prim_path, prim_type="override")

                over_prim = self.override_stage.GetPrimAtPath('{}/Animation'.format(prim_path))
                for attr in self.del_attrs:
                    over_prim.RemoveProperty(attr)
        #
        root_usd_path = '/ROOT/Group/Main'

        temp_layer = Sdf.Layer.CreateAnonymous()
        Sdf.CopySpec(source_layer, root_usd_path, temp_layer, '/temp')

        # stage.RemovePrim(root_usd_path)
        UsdGeom.Xform.Define(self.override_stage, root_usd_path)

        Sdf.CopySpec(temp_layer, '/temp', over_layer, root_usd_path)

        temp_layer.Clear()

        #
        self.override_stage.SetFramesPerSecond(get_fps())
        self.override_stage.SetTimeCodesPerSecond(get_fps())
        UsdGeom.SetStageUpAxis(self.override_stage, get_UpAxis(host="Maya"))

        self.override_stage.Export(self.save_path)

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
            else:
                over_vis = over_mesh.CreateVisibilityAttr()
                over_vis.Set('inherited')

    def copy_layer(self, over_stage, over_layer, source_layer, prim_path, prim_type="default"):
        temp_layer = Sdf.Layer.CreateAnonymous()
        Sdf.CopySpec(source_layer, prim_path, temp_layer, '/temp')

        if prim_type == "default":
            UsdGeom.Xform.Define(over_stage, prim_path)
        else:
            over_stage.OverridePrim(prim_path)

        Sdf.CopySpec(temp_layer, '/temp', over_layer, prim_path)
        temp_layer.Clear()


class OverrideMeshExporter(object):
    def __init__(self, source_path, frame_range, override_meshes=[],
                 root_usd_path='', shape_merge=True):
        self.shape_merge = shape_merge
        self.frame_range = frame_range
        self.root_usd_path = root_usd_path
        self.override_meshes = override_meshes

        self.tmp_path = os.path.join(
            source_path, r'tmp_{}'.format(OVERRIDE_MESHES_NAME))
        self.save_path = os.path.join(source_path, OVERRIDE_MESHES_NAME)

        self.del_attrs = [
            'extent', 'material:binding',
            'faceVertexCounts', 'faceVertexIndices', 'doubleSided',
            'normals',
            'xformOpOrder', 'xformOp:translate:pivot'
        ]

        if override_meshes:
            self._do_export()

    def _export_source(self):
        import maya.cmds as cmds

        # Export source
        cmds.select(self.override_meshes, add=True)
        cmds.mayaUSDExport(
            selection=True,
            frameRange=self.frame_range,
            file=self.tmp_path,
            stripNamespaces=1,
            filterTypes=[
                'parentConstraint', 'scaleConstraint', 'pointConstraint',
                'orientConstraint', 'aimConstraint'
            ],
            exportVisibility=1, eulerFilter=1,
            mergeTransformAndShape=self.shape_merge,
            exportDisplayColor=0, ign=1
        )
        cmds.select(cl=True)

    def __reset_model_hierarchy(self, stage):
        # Remove parent primitive
        layer = stage.GetRootLayer()
        if stage.GetDefaultPrim().GetName() != "ROOT":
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
            print(e)

        reset_model_grp = []
        for prim in stage.TraverseAll():
            prim_path = str(prim.GetPath())
            if re.search(r"Geometry.*ROOT$", prim_path):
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

    def _do_export(self):
        from reveries.common import get_fps
        from reveries.common.usd.utils import get_UpAxis

        # === Export Source ===
        self._export_source()

        # === Extractor Points Only ===
        stage = Usd.Stage.Open(self.tmp_path)
        stage = self.__reset_model_hierarchy(stage)

        override_stage = Usd.Stage.CreateInMemory()

        # Extractor point attribute
        for prim in stage.TraverseAll():
            if prim.GetTypeName() == "Mesh":
                prim_path = str(prim.GetPath())
                over_mesh_prim = override_stage.OverridePrim(prim_path)
                # Add attribute to none
                joint_attr = over_mesh_prim.CreateAttribute(
                    "skel:joints", Sdf.ValueTypeNames.TokenArray)
                joint_attr.Set([])
                joint_attr.SetCustom(False)

                skel_attr = over_mesh_prim.CreateRelationship("skel:skeleton")
                skel_attr.AddTarget('/None')
                skel_attr.SetCustom(False)

                # Get point attribute
                mesh = UsdGeom.Mesh(prim)
                points = mesh.GetPointsAttr()
                over_mesh = UsdGeom.Mesh(over_mesh_prim)
                over_points = over_mesh.CreatePointsAttr()

                for time_sample in points.GetTimeSamples():
                    over_points.Set(
                        points.Get(time_sample),
                        time=Usd.TimeCode(time_sample)
                    )
            # for attr in self.del_attrs:
            #     prim.RemoveProperty(attr)

        # Stage setting
        root_prim = override_stage.GetPrimAtPath('/ROOT')
        override_stage.SetDefaultPrim(root_prim)

        override_stage.SetFramesPerSecond(get_fps())
        override_stage.SetTimeCodesPerSecond(get_fps())
        UsdGeom.SetStageUpAxis(override_stage, get_UpAxis(host="Maya"))

        override_stage.SetStartTimeCode(stage.GetStartTimeCode())
        override_stage.SetEndTimeCode(stage.GetEndTimeCode())

        override_stage.Export(self.save_path)


class SkelCachePrimExporter(object):
    def __init__(
            self, out_dir, frame_range, file_name, file_uuid,
            rig_subset_id=None, variant_data=None
        ):
        self.frame_range = frame_range
        self.out_dir = out_dir
        self.rig_subset_id = rig_subset_id

        self.output_path = os.path.join(out_dir, file_name)
        self.output_all_geom_path = os.path.join(out_dir, SKELCACHEPRIM_ALL_GEOM_NAME)

        self.variant_data = variant_data
        self.file_uuid = file_uuid

        self._export()

    def _get_rig_prim(self):
        _filter = {"_id": io.ObjectId(self.rig_subset_id)}
        rig_data = io.find_one(_filter)

        _filter = {
            "name": "{}Prim".format(rig_data["name"]),
            "parent": rig_data["parent"]
        }
        rig_prim = io.find_one(_filter)
        return rig_prim

    def _get_rig_prim_file(self, reps_name='USD'):
        from reveries.common import get_publish_files

        rig_prim_data = self._get_rig_prim()
        rig_prim_path = get_publish_files.get_files(
            rig_prim_data["_id"], key='latestFileName').get(reps_name, "")

        # TODO: Add rigFinal publish
        _rig_final_path = os.path.abspath(
            os.path.join(
                os.path.dirname(rig_prim_path),
                r'..//_rigFinalPrim//rig.usda'
            )
        ).replace('\\', '/')
        if os.path.exists(_rig_final_path):
            return _rig_final_path

        return rig_prim_path

    def _get_all_geom_file(self):
        from reveries.common import get_publish_files

        rig_prim = self._get_rig_prim()
        return get_publish_files.get_files(
            rig_prim["_id"], key='latestFileName').get('USD_allGeom', '')

    def _export(self):
        rig_prim_file = self._get_rig_prim_file()
        if not rig_prim_file:
            raise RuntimeError(
                "Get rig usd file failed:\n"
                "rig_prim_file={}".format(rig_prim_file)
            )
        self._create_usd(rig_prim_file, self.output_path)

        # All geom
        all_geom_latest_file = self._get_all_geom_file()
        if all_geom_latest_file:
            self._create_usd(all_geom_latest_file, self.output_all_geom_path)

    def _create_usd(self, rig_prim_file, output_path):
        from reveries.common import get_fps
        from reveries.common.usd.utils import get_UpAxis

        stage = Usd.Stage.CreateInMemory()

        root_layer = stage.GetRootLayer()
        root_layer.subLayerPaths.append(
            r'./{}'.format(CTL_NAME.format(file_uuid=self.file_uuid))
        )
        if os.path.exists(os.path.join(self.out_dir, OVERRIDE_MESHES_NAME)):
            root_layer.subLayerPaths.append(r'./{}'.format(OVERRIDE_MESHES_NAME))
        root_layer.subLayerPaths.append(
            r'./{}'.format(SKELCACHE_NAME.format(file_uuid=self.file_uuid))
        )
        root_layer.subLayerPaths.append(rig_prim_file)

        # Add variant set
        if self.variant_data:
            grp_prim = stage.OverridePrim('/ROOT/Group')
            for _, _data in self.variant_data['data'].items():
                set_name = _data['set_name']
                set_key = _data['key']
                mv = grp_prim.GetVariantSet(set_name)
                mv.SetVariantSelection(set_key)

        UsdGeom.Xform.Define(stage, "/ROOT")
        root_prim = stage.GetPrimAtPath('/ROOT')
        stage.SetDefaultPrim(root_prim)
        stage.SetFramesPerSecond(get_fps())
        stage.SetTimeCodesPerSecond(get_fps())
        UsdGeom.SetStageUpAxis(stage, get_UpAxis(host="Maya"))

        stage.SetStartTimeCode(self.frame_range[0])
        stage.SetEndTimeCode(self.frame_range[1])

        # print(stage.GetRootLayer().ExportToString())
        stage.GetRootLayer().Export(output_path)


def export(out_dir, root_node, frame_range=[], rig_subset_id="", shape_merge=True, **kwargs):
    """
    Export USD skeleton cache and related files for a given Maya rig.

    This function orchestrates the export of several USD files required for
    skeleton caching workflows. It exports the source USD, processes skeleton
    data, handles override meshes, and generates the final cache prim USD.

    Args:
        out_dir (str): Output directory for exported USD files.
        root_node (str): The root node of the rig in Maya.
        frame_range (list): Frame range to export, e.g., [start, end].
        rig_subset_id (str, optional): The subset ID of the rig. If not provided,
            it will be determined from the root_node.
        shape_merge (bool, optional): Whether to merge transform and shape nodes
            during export. Defaults to True.

    Returns:
        None

    Raises:
        RuntimeError: If required rig USD files cannot be found.

    Workflow:
        1. Exports the source USD from Maya.
        2. Processes and cleans up skeleton cache data.
        3. Exports override meshes if present.
        4. Generates the final cache prim USD file.
    """

    import maya.cmds as cmds

    if not os.path.isdir(out_dir):
        os.makedirs(out_dir)

    # print('out_dir: ', out_dir)
    # print('root_node: ', root_node)
    # print('frame_range: ', frame_range)
    # print('rig_subset_id: ', rig_subset_id)
    # print('shape_merge: ', shape_merge)

    if not rig_subset_id:
        from reveries.maya import lib, pipeline
        namespace = lib.get_ns(root_node)[1:]
        container = pipeline.get_container_from_namespace(namespace)
        rig_subset_id = cmds.getAttr("{}.subsetId".format(container))

    root_node = cmds.ls(root_node, long=True)[0]
    root_usd_path = "/".join([s.split(":")[-1] for s in root_node.split("|")])
    # print("root_usd_path: ", root_usd_path)  # r'/rigDefault/ROOT'

    frame_step = kwargs.get('frame_step', 1.0)
    frame_sample = kwargs.get('frame_sample', 0.0)
    file_uuid = str(uuid.uuid4()).replace('-', '')[:5]

    # Export source
    src_exporter = SkeleCacheSourceExporter(
        out_dir, root_node, frame_range=frame_range, shape_merge=shape_merge,
        root_usd_path=root_usd_path,
        frame_step=frame_step, frame_sample=frame_sample
    )

    # Export skeleton cache usd
    SkelDataExtractor(
        source_path=src_exporter.source_path,
        root_usd_path=root_usd_path,
        rig_subset_id=rig_subset_id,
        variant_data=src_exporter.variant_data,
        lod_grp=src_exporter.lod_grp,
        frame_range=frame_range,
        file_uuid=file_uuid
        # override_mesh=exporter.override_mesh
    )

    # Export override mesh
    OverrideMeshExporter(
        out_dir, frame_range,
        override_meshes=src_exporter.override_mesh,
        root_usd_path=root_usd_path
    )

    # Export cache_prim.usd
    file_name = kwargs.get('file_name') or \
        SKELCACHEPRIM_NAME.format(file_uuid=file_uuid)
    if rig_subset_id:
        SkelCachePrimExporter(
            out_dir, frame_range, file_name, file_uuid,
            rig_subset_id=rig_subset_id,
            variant_data=src_exporter.variant_data,
        )

    print('Export skelcache cache done.')
