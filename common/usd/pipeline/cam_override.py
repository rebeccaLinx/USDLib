
import os
import uuid
import logging
import shutil

from avalon import io
from pxr import Usd, UsdGeom, Sdf

from reveries.common import get_publish_files
from reveries.common.usd import utils as usd_utils

log = logging.getLogger('CameraEditor')
log.setLevel(logging.INFO)

OVER_NAME = 'over_attr.usda'


def get_cam_usd_data(mr=None):
    _data = {'cam': {}}
    if mr:
        _data['cam']['shutter:close'] = mr
        _data['cam']['shutter:open'] = mr * -1

    return _data


class CameraAttrOverride(object):
    def __init__(
            self, shot_name, cam_subset_name, publish=False,
            output_dir=None, mr_value=None, mode='create', cam_usd_path=None
    ):
        """
        Create camera attribute override usd file
        :param shot_name:
        :param cam_subset_name:
        :param publish: (bool)
        :param output_dir:
        :param mr_value: (float) motion blur value
        :param mode: create/edit
        """

        self.shot = io.find_one({'name': shot_name, 'type': 'asset'})
        assert self.shot, '{} not found in mongoDB'.format(shot_name)

        self.cam_subset = io.find_one({
            'parent': self.shot['_id'], 'name': cam_subset_name})
        if mode in ['edit']:
            assert self.cam_subset, '{} not found in {}'.format(cam_subset_name, shot_name)

        self.cam_prim_path = r'/ROOT/ms_shotCam_grp/ms_shotCam'
        self.mr_value = mr_value

        self.src_cam_usd_path = cam_usd_path or get_publish_files.get_files(
            self.cam_subset["_id"], key='entryFileName').get("USD", "")
        log.info('src_cam_usd={}'.format(self.src_cam_usd_path))
        assert self.src_cam_usd_path, 'Previous camera not found in publish.'

        self.output_dir = output_dir or self._get_output_dir()
        self.over_path = r'{}/{}'.format(self.output_dir, OVER_NAME)
        self.cam_usd_path = r'{}/{}'.format(
            self.output_dir, os.path.basename(self.src_cam_usd_path))

        self.publish = publish
        self.comment = ''
        self.mode = mode

    def _get_output_dir(self):
        _dir = io.mapped_paths(r'C:/temp/usd/output_{}'.format(
            str(uuid.uuid4()).replace('-', '')[:5]))

        if not os.path.exists(_dir):
            os.makedirs(_dir)
            os.chmod(_dir, 777)
        return _dir

    def update(self):
        self.create_override_usd()
        self.update_cam_usd()

        if self.publish:
            self._publish()

    def create_override_usd(self):
        stage = Usd.Stage.CreateInMemory()
        stage.OverridePrim(self.cam_prim_path)

        if self.mr_value:
            stage = self._edit_mr_value(stage)

        root_prim = stage.GetPrimAtPath("/ROOT")
        stage.SetDefaultPrim(root_prim)

        # print(stage.GetRootLayer().ExportToString())
        stage.GetRootLayer().Export(self.over_path)

    def _edit_mr_value(self, stage):
        prim = stage.GetPrimAtPath(self.cam_prim_path)

        close_attr = prim.CreateAttribute(
            'shutter:close', Sdf.ValueTypeNames.Double)
        close_attr.Set(self.mr_value)
        close_attr.SetCustom(False)

        prim = stage.GetPrimAtPath(self.cam_prim_path)
        close_attr = prim.CreateAttribute(
            'shutter:open', Sdf.ValueTypeNames.Double)
        close_attr.Set(self.mr_value * -1)
        close_attr.SetCustom(False)

        self.comment += 'Set shutter to {}'.format(self.mr_value)

        return stage

    def update_cam_usd(self):
        if self.mode in ['edit']:
            shutil.copy2(self.src_cam_usd_path, self.cam_usd_path)

        src_stage = usd_utils.open_stage(self.cam_usd_path)
        root_layer = src_stage.GetRootLayer()

        if './{}'.format(OVER_NAME) in root_layer.subLayerPaths:
            return

        root_layer.subLayerPaths.append('./{}'.format(OVER_NAME))
        src_stage.GetRootLayer().Export(self.cam_usd_path)

        log.info('Update cam_usd={}'.format(self.cam_usd_path))

    def _publish(self):
        from reveries.common.publish import publish_subset, \
            publish_version, \
            publish_representation, publish_latest
        from reveries.common.usd.pipeline import cam_prim_export

        pre_ver = io.find_one(
            {'type': 'version', 'parent': self.cam_subset['_id']}, sort=[("name", -1)])
        pub_data = pre_ver['data'].get('usd_data', {})

        cam_data = get_cam_usd_data(mr=self.mr_value)
        pub_data.update(cam_data)

        # === Publish version === #
        version_id = publish_version.publish(
            self.cam_subset['_id'], task=pre_ver['data']['task'],
            usd_data=pub_data, comment=self.comment
        )

        # === Publish representation === #
        name = 'USD'
        reps_data = {
            'entryFileName': os.path.basename(self.cam_usd_path),
        }
        reps_id = publish_representation.publish(
            version_id, name, [self.cam_usd_path, self.over_path],
            delete_source=False, data=reps_data
        )
        if reps_id:
            print('subset name: {}\nsubset id: {}\npublish done.\n'.format(
                self.cam_subset['name'], self.cam_subset['_id']))

        # === Publish camPrim === #
        cam_prim_export.CameraPrimExport.export(self.shot['name'], publish=True)
