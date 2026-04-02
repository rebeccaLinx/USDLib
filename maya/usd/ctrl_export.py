import os
import uuid
import re
import json
import logging

from avalon import io

from pxr import Usd, UsdGeom, Sdf

from reveries.common import get_fps
from reveries.maya import lib
from reveries.common.usd import utils as usd_utils

log = logging.getLogger('CtrlEditor')
log.setLevel(logging.INFO)

CTL_GRP_NAME = 'usd_ctl_grp'
CTL_FILE = 'ctrl_{file_uuid}.usd'
SRC_FILE = 'src.usd'


class CtrlDataExporter(object):
    def __init__(
            self, root_node, out_dir=None, frame_range=[], root_usd_path=None,
            ctl_vis=True, **kwargs
        ):

        self.root_node = root_node
        self.rig_ns = lib.get_ns(root_node)[1:]
        self.frame_range = frame_range
        self.out_dir = out_dir or self._get_output_dir()

        self.root_usd_path = root_usd_path
        self.ctl_vis = ctl_vis
        self.file_uuid = kwargs.get('file_uuid') or str(uuid.uuid4()).replace('-', '')[:5]

        self.export_path = r'{}/{}'.format(self.out_dir, CTL_FILE.format(file_uuid=self.file_uuid))
        self.source_path = r'{}/{}'.format(self.out_dir, SRC_FILE)

        self.frame_step = kwargs.get('frame_step', 1.0)
        self.frame_sample = kwargs.get('frame_sample', 0.0)

        self._load_plugin()
        self._export()

    def _get_output_dir(self):
        _dir = io.mapped_paths(r'C:/temp/usd/output_{}'.format(
            str(uuid.uuid4()).replace('-', '')[:5]))

        if not os.path.exists(_dir):
            os.makedirs(_dir)
            os.chmod(_dir, 777)
        return _dir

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

    def _export(self):
        import maya.cmds as cmds
        from reveries.common import get_fps
        from reveries.common.usd.utils import get_UpAxis

        rig_root = r'{}:ROOT'.format(self.rig_ns)
        if not cmds.objExists(rig_root):
            raise Exception('{} not found'.format(rig_root))

        self._export_src()

        # Export usd
        root_node = cmds.ls(rig_root, long=True)[0]
        # root_usd_path = "/".join(
        #     [s.split(":")[-1] for s in root_node.split("|")])
        
        root_usd_path = '/{}'.format(CTL_GRP_NAME)

        stage = Usd.Stage.Open(self.source_path)
        layer = stage.GetRootLayer()

        # Reset hierarchy
        destination_path = '/ROOT'
        UsdGeom.Xform.Define(stage, destination_path)

        destination_path = '/ROOT/Ctrl'
        UsdGeom.Xform.Define(stage, destination_path)

        temp_layer = Sdf.Layer.CreateAnonymous()
        Sdf.CopySpec(layer, root_usd_path, temp_layer, '/temp')
        stage.RemovePrim(root_usd_path)
        
        Sdf.CopySpec(temp_layer, '/temp', layer, destination_path)
        temp_layer.Clear()

        try:
            del_prim = "/{}".format(root_usd_path.split("/")[1])
            stage.RemovePrim(del_prim)
        except Exception as e:
            print(e)
        
        # Add visibility
        if not self.ctl_vis:
            ctl_prim = stage.GetPrimAtPath(destination_path)
            xform = UsdGeom.Xform(ctl_prim)
            over_vis = xform.CreateVisibilityAttr()
            over_vis.Set("invisible")

        # Set root primitive
        root_prim = stage.GetPrimAtPath('/ROOT')
        stage.SetDefaultPrim(root_prim)

        stage.SetFramesPerSecond(get_fps())
        stage.SetTimeCodesPerSecond(get_fps())
        UsdGeom.SetStageUpAxis(stage, get_UpAxis(host="Maya"))

        # print(stage.GetRootLayer().ExportToString())
        stage.GetRootLayer().Export(self.export_path)
    
    @staticmethod
    def split_ctl_data(
        source_outpath, output_dir, start_frame=None, end_frame=None,
        file_uuid=None
    ):
        _file_uuid = file_uuid or str(uuid.uuid4()).replace('-', '')[:5]

        # Copy stage
        src_stage = usd_utils.open_stage(
            source_outpath, add_mask='usd_ctl_grp')
        
        new_layer = Sdf.Layer.CreateAnonymous()
        new_layer.TransferContent(src_stage.GetRootLayer())
        ctl_stage = Usd.Stage.Open(new_layer)

        src_layer = src_stage.GetRootLayer()
        default_prim_name = src_layer.defaultPrim
        if ':' in default_prim_name:
            default_prim_name = default_prim_name.split(':')[-1]
        src_stage = None

        # Remove unused primitive
        UsdGeom.Xform.Define(ctl_stage, '/ROOT')
        ctrl_path = r'/ROOT/Ctrl'
        source_layer = ctl_stage.GetRootLayer()

        temp_layer = Sdf.Layer.CreateAnonymous()
        Sdf.CopySpec(source_layer, '/usd_ctl_grp', temp_layer, '/temp')
        ctl_stage.RemovePrim('/{}'.format(default_prim_name))
        UsdGeom.Xform.Define(ctl_stage, ctrl_path)
        Sdf.CopySpec(temp_layer, '/temp', source_layer, ctrl_path)
        temp_layer.Clear()

        # ctrl_prim = ctl_stage.OverridePrim(ctrl_path)
        # ctrl_prim.SetActive(False)
        # Add visibility
        ctl_prim = ctl_stage.GetPrimAtPath('/ROOT/Ctrl')
        xform = UsdGeom.Xform(ctl_prim)
        over_vis = xform.CreateVisibilityAttr()
        over_vis.Set("invisible")

        # Set metadata
        if start_frame:
            ctl_stage.SetStartTimeCode(start_frame)
        if end_frame:
            ctl_stage.SetEndTimeCode(end_frame)

        root_prim = ctl_stage.GetPrimAtPath('/ROOT')
        ctl_stage.SetDefaultPrim(root_prim)

        ctl_stage.SetFramesPerSecond(get_fps())
        ctl_stage.SetTimeCodesPerSecond(get_fps())
        ctl_stage.RemovePrim('/usd_ctl_grp')

        output_path = r'{}/{}'.format(output_dir, CTL_FILE.format(file_uuid=_file_uuid))
        ctl_stage.GetRootLayer().Export(output_path)
    
    @staticmethod
    def copy_ctrl(root_node):
        import maya.cmds as cmds

        # Copy controller
        rig_ns = lib.get_ns(root_node)[1:]
        set_name = '{}:ControlSet'.format(rig_ns)
        src_ctrls = cmds.sets(set_name, query=True) or []

        if cmds.objExists(CTL_GRP_NAME):
            cmds.delete(CTL_GRP_NAME)
        cmds.group(name=CTL_GRP_NAME, empty=True, world=True)

        for _src_ctrl in src_ctrls:
            if not cmds.objExists(_src_ctrl):
                continue
            new_nodes = cmds.duplicate(_src_ctrl, name='{}_bk'.format(_src_ctrl))[0]
            # unlock
            for _attr in ['tx', 'ty', 'tz', 'rx', 'ry', 'rz']:
                cmds.setAttr('{}.{}'.format(new_nodes, _attr), lock=False)
            cmds.parentConstraint(_src_ctrl, new_nodes, weight=1)
            cmds.parent(new_nodes, CTL_GRP_NAME)
        
        del_objs = []
        for _obj in cmds.listRelatives(CTL_GRP_NAME, path=True):
            sub_objs = cmds.listRelatives(_obj, allDescendents=True, path=True) or []
            if sub_objs:
                for _sub_obj in sub_objs:
                    if cmds.objectType(_sub_obj) not in ['nurbsCurve', 'parentConstraint']:
                        del_objs.append(_sub_obj)
        cmds.delete(del_objs)

    def _export_src(self):
        import maya.cmds as cmds

        # Copy controller
        self.copy_ctrl(self.root_node)

        # Export ctrl
        cmds.select(CTL_GRP_NAME)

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
            mergeTransformAndShape=True,
            exportDisplayColor=0, ign=1,
            exportInstances=False,
            frameStride=self.frame_step,
            frameSample=self.frame_sample
        )

        if cmds.objExists(CTL_GRP_NAME):
            cmds.delete(CTL_GRP_NAME)

        cmds.select(cl=True)
        log.info('src={}'.format(self.source_path))


def export(ctrl_node, out_dir=None, frame_range=[]):
    import maya.cmds as cmds

    ctrl_node = cmds.ls(ctrl_node, long=True)[0]

    # Export source
    exporter = CtrlDataExporter(
        ctrl_node, out_dir=out_dir, frame_range=frame_range
    )

    log.info('Export ctrl usd done.')
    return exporter
