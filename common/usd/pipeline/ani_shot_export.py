# -*- coding: utf-8 -*-
import os
import uuid
from avalon import io

from pxr import Usd, Sdf, UsdGeom
# from reveries import common as utils
from ms.usd import util as usd_utils
from reveries.common import utils
from reveries.common import (
    get_frame_range, get_publish_files,
    check_asset_type_from_ns
)
from reveries.common import get_fps
from shot_manager import utils as sm_utils

ANI_CACHE_FAMILY = [
    'reveries.pointcache.usd',
    "reveries.pointcache",
    'reveries.usd.skeletoncache',
    'reveries.skeletoncache',
    'reveries.ctrl.usd'
]
ANIPRIM_NAME = 'ani_prim.usda'
ARNOLD_PROCEDURAL = 'arnold_procedural.usda'


class AniUsdBuilder(object):
    def __init__(
            self, shot_name='', output_dir=None,
            frame_in=None, frame_out=None, publish=False, **kwargs
    ):
        self.stage = None
        self.frame_in = frame_in
        self.frame_out = frame_out
        self.shot_name = shot_name
        self.asset_usd_dict = {}
        self.publish = publish
        self.comment = kwargs.get('comment')

        self.output_dir = output_dir or self._get_output_dir()
        self.output_path = r'{}/{}'.format(self.output_dir, ANIPRIM_NAME)

        self.ai_output_path = r'{}/{}'.format(self.output_dir, ARNOLD_PROCEDURAL)
        self.pc_grp_mapping = {}
        self.other_usd_files = []
        self.dependencies = {}

        self.get_publisher = get_publish_files.GetPublishData()

        self._get_shot_data()

    def _get_output_dir(self):
        _dir = io.mapped_paths(r'C:/temp/usd/output_{}'.format(
            str(uuid.uuid4()).replace('-', '')[:5]))

        if not os.path.exists(_dir):
            os.makedirs(_dir)
            os.chmod(_dir, 777)

        # print('output_dir={}'.format(_dir))
        return _dir

    def _get_shot_data(self):
        """
        Get shot data.
        asset_usd_dict = {
            'Char': {
                u'BoxC_rig_01_': u'/.../v003/USD/pointcache_prim.usda'
            },
            'props': {
            }
        }
        """
        if not self.frame_in or not self.frame_out:
            self.frame_in, self.frame_out = get_frame_range.get(self.shot_name)

        # Get shot id
        _filter = {"type": "asset", "name": self.shot_name}
        self.shot = io.find_one(_filter)
        shot_id = self.shot['_id']

        # Get animation cache
        _filter = {
            "type": "subset", "parent": shot_id,
            "data.subsetGroup": {"$nin": ["Trash Bin", "TDtest"]},
            "data.families": {
                "$in": ANI_CACHE_FAMILY
            }
        }
        subsets = io.find(_filter)
        for subset in subsets:
            subset_name = subset['name']

            loader_group = subset["data"].get("subsetGroup", "")
            if not loader_group:
                continue

            if not loader_group.startswith("Animation"):
                continue

            # Check family
            families = subset['data']["families"]

            if set(families).intersection(set(ANI_CACHE_FAMILY)):
                ns = usd_utils.get_group_name(subset)

                _version = io.find_one({
                    "type": "version", "parent": subset["_id"]},
                    sort=[("name", -1)]
                )

                # h_sg == houdini scene graph
                h_sg_name = usd_utils.get_scene_graphy_name(subset, _version)
                if not h_sg_name:
                    continue

                files = get_publish_files.get_files(
                    subset['_id'],
                    version=_version['name'], key='entryFileName').get('USD', '')
                # self.asset_usd_dict.setdefault(h_sg_name, dict())[ns] = files
                self.asset_usd_dict.setdefault(h_sg_name, dict()).setdefault(ns, dict()).update({
                    'usd_file':  files,
                    'subset': subset,
                    'version': _version
                })

        # from pprint import pprint
        # pprint(self.asset_usd_dict)

    def _create_prim(self, prim_path, stage):
        _num = 2
        split_num = prim_path.count('/') + _num
        for _ in prim_path.split('/'):
            if split_num == _num:
                break
            _m = '/'.join(prim_path.split('/')[:_num])
            _num += 1
            UsdGeom.Xform.Define(stage, _m)

    def _build(self):
        from reveries.common.usd.utils import get_UpAxis

        self.stage = Usd.Stage.CreateInMemory()
        self.stage.SetStartTimeCode(self.frame_in)
        self.stage.SetEndTimeCode(self.frame_out)

        self.stage.SetFramesPerSecond(get_fps())
        self.stage.SetTimeCodesPerSecond(get_fps())
        UsdGeom.SetStageUpAxis(self.stage, get_UpAxis(host="Maya"))

        # Create ani prim
        shot_define = UsdGeom.Xform.Define(self.stage, "/ROOT")
        self.stage.GetRootLayer().documentation = \
            "Animation shot usd for {}".format(self.shot_name)

        for _grp_type in self.asset_usd_dict.keys():
            _prim_path = "/ROOT/Assets/{}".format(_grp_type)
            self._create_prim(_prim_path, self.stage)
            for _grp_name, _data in self.asset_usd_dict[_grp_type].items():
                _instance_path = "/ROOT/Assets/{}/{}".format(_grp_type, _grp_name)
                UsdGeom.Xform.Define(self.stage, _instance_path)

                _usd_path = _data.get('usd_file')
                if not _usd_path:
                    continue
                
                _prim = self.stage.GetPrimAtPath(_instance_path)
                _prim.GetReferences().SetReferences(
                    [Sdf.Reference(_usd_path)]
                )
                
                self.pc_grp_mapping.setdefault(str(_data['subset']['_id']), dict()).update({
                    'usd_grp_path': _instance_path,
                    'usd_grp_name': _grp_name,
                    'subset_name': _data['subset']['name'],
                    'version': _data['version']['name'],
                    'version_id': str(_data['version']['_id']),
                })                  

        # Add camera sublayer
        root_layer = self.stage.GetRootLayer()
        # cam_prim_file = self._get_camera_prim_files(self.shot_name)
        # if cam_prim_file:
        #     root_layer.subLayerPaths.append(cam_prim_file)

        root_prim = self.stage.GetPrimAtPath('/ROOT')
        self.stage.SetDefaultPrim(root_prim)

        # Override camera variant set
        # ani_cam_subset_name = self._get_ani_cam_subset_name(self.shot_name)
        # if ani_cam_subset_name:
        #     over_xform_prim = self.stage.OverridePrim("/ROOT/Camera")
        #     # variants = over_xform_prim.GetVariantSets(). \
        #     #     AddVariantSet("camera_subset")
        #     # variants.SetVariantSelection(ani_cam_subset_name)

        #     vs = over_xform_prim.GetVariantSet("camera_subset")
        #     vs.SetVariantSelection(ani_cam_subset_name)

        # Add arnold standin
        self._add_arnold_standin()

        if os.path.exists(self.ai_output_path):
            root_layer.subLayerPaths.append('./{}'.format(ARNOLD_PROCEDURAL))

        # Add reveries.usd
        self._add_default_usd()

        self.stage.GetRootLayer().Export(self.output_path)
        # print(self.stage.GetRootLayer().ExportToString())
    
    def _add_default_usd(self):
        _filter = {
            'parent': self.shot['_id'],
            'data.families': 'reveries.usd',
            'data.subsetGroup': 'Animation'
        }
        subsets = [s for s in io.find(_filter)]
        if not subsets:
            return

        root_layer = self.stage.GetRootLayer()

        for subset in subsets:
            version = io.find_one(
                {'parent': subset['_id']}, sort=[('name', -1)])
            if not version:
                continue

            usd_file = self.get_publisher.get_files(
                subset['_id'], key='latestFileName').get('USD', '')
            if not usd_file:
                usd_file = self.get_publisher.get_files(
                    subset['_id'], key='entryFileName').get('USD', '')
            if not usd_file:
                continue
            
            if version['data'].get('usd_type', '').lower() in ['sublayer']:
                root_layer.subLayerPaths.append(usd_file)
            else:
                _prim_path = "/ROOT/{}".format(subset['name'].replace('.', '_'))
                UsdGeom.Xform.Define(self.stage, _prim_path)

                _prim = self.stage.GetPrimAtPath(_prim_path)
                _prim.GetReferences().SetReferences(
                    [Sdf.Reference(usd_file)]
                )

            self.dependencies.setdefault(str(self.get_publisher.version['_id']), dict()).update({
                'count': 1
            })

    def _add_arnold_standin(self):
        _filter = {
            'parent': self.shot['_id'],
            'data.families': 'reveries.standin',
            'data.subsetGroup': 'Sim'
        }
        subsets = [s for s in io.find(_filter)]
        if not subsets:
            return

        ass_stage = Usd.Stage.CreateInMemory()

        for subset in subsets:
            version = io.find_one(
                {'parent': subset['_id']}, sort=[('name', -1)])
            if not version:
                continue

            file = get_publish_files.get_files(
                subset['_id'], key='entryFileName').get('Ass', '')

            if not file:
                continue

            s_frame = int(version['data']['startFrame'])
            e_frame = int(version['data']['endFrame'])

            file_dir = os.path.dirname(file)

            h_sg_name = usd_utils.get_scene_graphy_name(subset, version)

            grp_prim_path = r'/ROOT/Assets/{}'.format(h_sg_name)
            self._create_prim(grp_prim_path, ass_stage)

            procedural_prim_path = '{}/{}'.format(
                grp_prim_path, subset['name'])
            procedural_prim = ass_stage.DefinePrim(
                procedural_prim_path, 'ArnoldProcedural')
            filename_attr = procedural_prim.CreateAttribute(
                'arnold:filename', Sdf.ValueTypeNames.Asset)

            for frame in range(s_frame, e_frame + 1):
                filename_attr.Set(
                    Sdf.AssetPath(
                        r'{}/{}.{:04d}.ass'.format(
                            file_dir, subset['name'], frame)
                    ),
                    time=frame
                )

        root_prim = ass_stage.GetPrimAtPath('/ROOT')
        ass_stage.SetDefaultPrim(root_prim)
        ass_stage.SetStartTimeCode(self.frame_in)
        ass_stage.SetEndTimeCode(self.frame_out)
        ass_stage.SetFramesPerSecond(get_fps())
        ass_stage.SetTimeCodesPerSecond(get_fps())

        ass_stage.GetRootLayer().Export(self.ai_output_path)
        # print(ass_stage.GetRootLayer().ExportToString())

    def _get_ani_cam_subset_name(self, shot_name):
        # _filter = {'type': 'asset', 'name': shot_name}
        # shot_data = io.find_one(_filter)

        _filter = {
            'type': 'subset',
            'data.task': 'animation',
            'data.families': 'reveries.camera',
            'parent': self.shot['_id']
        }
        subset_data = io.find_one(_filter)

        if subset_data:
            return subset_data.get("name", None)
        else:
            return None

    def _get_camera_prim_files(self, shot_name):
        _filter = {
            "parent": self.shot["_id"],
            # "name": "camPrim",
            "type": "subset",
            "data.families": "reveries.camera.usd"
        }
        subset_data = io.find_one(_filter)
        if subset_data:
            latest_file = get_publish_files.get_files(
                subset_data["_id"],
                key="latestFileName").get("USD", "")
            if not latest_file:
                latest_file = get_publish_files.get_files(
                    subset_data["_id"],
                    key="entryFileName").get("USD", "")
            return latest_file

        return None

    def export(self):
        self._build()

        if self.publish:
            self._do_publish(self.output_path)

    def _do_publish(self, output_path):
        from reveries.common.publish import publish_subset, \
            publish_version, \
            publish_representation, publish_latest

        # === Publish subset === #
        subset_name = 'aniPrim'
        families = ['reveries.ani.usd']
        subset_id = publish_subset.publish(
            self.shot['_id'], subset_name, families,
            subsetGroup='Animation',
        )

        # === Publish version === #
        for _sub_id, _usd_data in self.pc_grp_mapping.items():
            self.dependencies.setdefault(_usd_data['version_id'], dict()).update({
                'count': 1
            })
        version_id = publish_version.publish(
            subset_id, task='global', comment=self.comment,
            usd_data=self.pc_grp_mapping,
            dependencies=self.dependencies
        )

        # === Publish representation === #
        name = 'USD'
        reps_data = {
            'entryFileName': os.path.basename(output_path),
        }
        pub_files = [output_path]
        if os.path.exists(self.ai_output_path):
            pub_files.append(self.ai_output_path)
        reps_id = publish_representation.publish(
            version_id, name, pub_files,
            delete_source=False,
            data=reps_data
        )
        if reps_id:
            print('subset name: {}\nsubset id: {}\npublish done.\n'.format(
                subset_name, subset_id))

        # === Publish latest === #
        publish_latest.publish(subset_id)
        return True
