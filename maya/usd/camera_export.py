import os
import uuid
import logging

from avalon import io, api

CAM_FILE_NAME = 'camera.usd'
CAM_NAME = 'ms_shotCam'
CAM_GRP = '{}_grp'.format(CAM_NAME)


class CameraExport(object):
    def __init__(
            self, shot_name, src_cam_shape, frame_range=[],
            output_path=None, ratio_check=True, **kwargs
        ):
        import maya.cmds as cmds

        self.shot_name = shot_name
        self.src_cam_shape = src_cam_shape
        self.output_path = output_path or self._get_output_path()
        self.output_dir = os.path.dirname(self.output_path)

        self.ratio_check = ratio_check
        self.mr_value = kwargs.get('mr_value')

        if not frame_range:
            self.start_frame = cmds.playbackOptions(query=True, ast=True)
            self.end_frame = cmds.playbackOptions(query=True, aet=True)
            self.frame_range = [self.start_frame, self.end_frame]
        else:
            self.frame_range = frame_range
            self.start_frame, self.end_frame = frame_range

        self.log = logging.getLogger('CameraExport')

    def _get_output_path(self):
        _dir = io.mapped_paths(r'C:/temp/usd/output_{}'.format(
            str(uuid.uuid4()).replace('-', '')[:5]))

        if not os.path.exists(_dir):
            os.makedirs(_dir)
            os.chmod(_dir, 777)

        return r'{}/{}'.format(_dir, CAM_FILE_NAME)

    def export(self):
        self._export_usd()
        if self.mr_value:
            self._export_mr_file()

    def _export_mr_file(self):
        from reveries.common.usd.pipeline import cam_override

        editor = cam_override.CameraAttrOverride(
            self.shot_name, '',
            output_dir=self.output_dir,
            mr_value=self.mr_value,
            cam_usd_path=self.output_path
        )
        editor.update()

    def _export_usd(self):
        import maya.cmds as cmds
        from reveries.maya.usd.maya_export import MayaUsdExporter

        # === Create clean camera === #
        new_cam_name, cons_name = self._create_clean_cam()

        # === Get camera info === #
        cam_transform = cmds.listRelatives(
            new_cam_name, parent=True, fullPath=True)[0]
        camera_shape = cmds.listRelatives(new_cam_name, shapes=True)[0]

        if self.ratio_check:
            self._check_film_gata(camera_shape)

        # Start export camera usd
        cmds.select(cam_transform)

        exporter = MayaUsdExporter(
            export_path=self.output_path, export_selected=True,
            frame_range=self.frame_range
        )
        exporter.exportUVs = False
        exporter.mergeTransformAndShape = True
        exporter.animation = True
        exporter.eulerFilter = True
        exporter.exportColorSets = False
        exporter.exportDisplayColor = False
        exporter.export(force=True)
        self.log.info(
            "Export usd file for camera \"{}\"\n"
            "Export path: {}".format(cam_transform, self.output_path)
        )

        self._check_root_prim()

        # Delete
        for _obj in [cam_transform, cons_name]:
            if cmds.objExists(_obj):
                cmds.delete(_obj)

    def _check_root_prim(self):
        from pxr import Usd, Sdf, UsdGeom, Kind

        stage = Usd.Stage.Open(self.output_path)
        root_layer = stage.GetRootLayer()

        root_exists = root_layer.GetPrimAtPath("/ROOT")
        default_prim_name = stage.GetDefaultPrim().GetName()
        if root_exists and default_prim_name == "ROOT":
            return

        destination_path = '/ROOT/{}'.format(default_prim_name)
        old_usd_path = '/{}'.format(default_prim_name)

        temp_layer = Sdf.Layer.CreateAnonymous()
        Sdf.CopySpec(root_layer, old_usd_path, temp_layer, '/temp')
        stage.RemovePrim(old_usd_path)

        UsdGeom.Xform.Define(stage, destination_path)
        Sdf.CopySpec(temp_layer, '/temp', root_layer, destination_path)
        temp_layer.Clear()

        root_prim = stage.GetPrimAtPath('/ROOT')
        stage.SetDefaultPrim(root_prim)

        # Update kind
        cam_grp_prim = UsdGeom.Xform.Define(stage, r'/ROOT/{}'.format(CAM_GRP))
        Usd.ModelAPI(root_prim).SetKind(Kind.Tokens.group)
        Usd.ModelAPI(cam_grp_prim).SetKind(Kind.Tokens.group)

        # Edit clippingRange
        cam_prim = stage.GetPrimAtPath('/ROOT/ms_shotCam_grp/ms_shotCam')
        cam_prim.RemoveProperty('clippingRange')

        new_attr = cam_prim.CreateAttribute('clippingRange', Sdf.ValueTypeNames.Float2)
        new_attr.Set((0.001, 10000))
        new_attr.SetCustom(False)

        stage.GetRootLayer().Export(self.output_path)
        # print(stage.GetRootLayer().ExportToString())

    def _create_clean_cam(self):
        import maya.cmds as cmds
        from reveries import utils
        from reveries.maya import utils as maya_utils

        # src_cam_shape = 'FMCR:FMCR_Main_CamShape'
        new_cam_name = CAM_NAME
        new_cam_grp = CAM_GRP
        cam_transform = cmds.listRelatives(
            self.src_cam_shape, parent=True, fullPath=True)[0]

        if cmds.objExists(new_cam_grp):
            cmds.delete(new_cam_grp)

        # Duplicate camera
        dup_name = cmds.duplicate(self.src_cam_shape, rr=1)[0]
        new_cam_name = cmds.rename(dup_name, new_cam_name)

        # Delete children
        cam_children = cmds.listRelatives(
            new_cam_name, allDescendents=True, fullPath=True)
        if len(cam_children) > 1:
            for _child in cam_children:
                if cmds.objectType(_child) in ['camera']:
                    continue
                else:
                    cmds.delete(_child)

        for attr in ['translate', 'scale', 'rotate']:
            for axial in ['X', 'Y', 'Z']:
                cmds.setAttr("{}.{}{}".format(new_cam_name, attr, axial), lock=0)
        try:
            cmds.parent(new_cam_name, w=True)
        except:
            pass
        cmds.group(new_cam_name, name=new_cam_grp, world=True)

        # Copy key to new camera
        maya_utils.copy_animation(source=cam_transform, destination=new_cam_name)
        for attr in ['translate', 'scale', 'rotate']:
            for axial in ['X', 'Y', 'Z']:
                cmds.cutKey("{}.{}{}".format(new_cam_name, attr, axial), clear=True)
        
        for attr in ['scale']:
            for axial in ['X', 'Y', 'Z']:
                cmds.setAttr("{}.{}{}".format(new_cam_name, attr, axial), 1)
        
        # Add constrain
        cons_name = cmds.parentConstraint(cam_transform, new_cam_name, weight=1)[0]
        cmds.parent(cons_name, w=True)

        # Connections
        for attr in ['focalLength']:
            new_cam_shape = cmds.listRelatives(new_cam_name, shapes=True)[0]
            source_attr = cmds.listConnections(
                "{}.{}".format(self.src_cam_shape, attr), s=1, d=0, plugs=1)
            if source_attr:
                if cmds.nodeType(source_attr[0]) not in ["animCurveTA", "animCurveTU"]:
                    cmds.setAttr("{}.{}".format(new_cam_shape, attr), lock=0)
                    cmds.connectAttr(
                        source_attr[0], '{}.{}'.format(new_cam_shape, attr))

        # Add scale 100
        # if utils.get_linear_unit_data(asset_name=self.shot_name) not in ['meter']:
        #     for axial in ['X', 'Y', 'Z']:
        #         cmds.setAttr("{}.scale{}".format(new_cam_name, axial), 100)

        return new_cam_name, cons_name

    def _check_film_gata(self, cam_shape):
        from reveries.utils import get_resolution_data
        import maya.cmds as cmds
        
        res_width, res_height = get_resolution_data()  # 1920, 1080

        cam_aperture_h = cmds.getAttr(
            "{}.horizontalFilmAperture".format(cam_shape))
        cam_aperture_v = cmds.getAttr(
            "{}.verticalFilmAperture".format(cam_shape))

        if '{:.1f}'.format(res_width/res_height) == '{:.1f}'.format(cam_aperture_h/cam_aperture_v):
            return

        # old_aperture_h = cmds.getAttr(
        #     "{}.horizontalFilmAperture".format(cam_shape))  # 1.417
        # self.old_aperture_v = cmds.getAttr(
        #     "{}.verticalFilmAperture".format(cam_shape))  # 0.945

        # aperture_h = 1.417
        # aperture_v = res_width*cam_aperture_h/res_height
        aperture_h = (res_width/res_height)*cam_aperture_v
        if cmds.getAttr("{}.horizontalFilmAperture".format(cam_shape), lock=1):
            cmds.setAttr("{}.horizontalFilmAperture".format(cam_shape), lock=0)

            # Fix in maya2022
            if cmds.attributeQuery('cameraAperture', node=cam_shape, exists=True):
                cmds.setAttr("{}.cameraAperture".format(cam_shape), lock=0)

        cmds.setAttr("{}.horizontalFilmAperture".format(cam_shape), aperture_h)

        self.log.info(
            "Set camera verticalFilmAperture to {}".format(aperture_h))
