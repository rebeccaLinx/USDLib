import os
import uuid

from avalon import io

from pxr import Usd, Sdf, UsdGeom, Kind
from reveries.common import get_frame_range, get_publish_files, get_fps

from ms.usd import util as usd_utils

LAYPRIM_NAME = 'lay_prim.usda'
LAYJSON_NAME = 'layout.json'

LAY_CACHE_FAMILY = [
    'reveries.pointcache.usd',
    "reveries.pointcache",
    'reveries.usd.skeletoncache',
    'reveries.skeletoncache',
    'reveries.ctrl.usd'
]


class LayoutUSDExport(object):
    def __init__(self, shot_name, output_dir=None, publish=False):
        self.output_dir = output_dir or self._get_output_dir()
        self.output_path = r'{}/{}'.format(self.output_dir, LAYPRIM_NAME)
        self.json_path = r'{}/{}'.format(self.output_dir, LAYJSON_NAME)
        self.publish = publish

        self.shot_name = shot_name
        self.shot = io.find_one({'name': shot_name, 'type': 'asset'})

        self.dependencies = {}
        self.pub_getter = get_publish_files.GetPublishData()


    def _get_output_dir(self):
        _dir = io.mapped_paths(r'C:/temp/usd/output_{}'.format(
            str(uuid.uuid4()).replace('-', '')[:5]))

        if not os.path.exists(_dir):
            os.makedirs(_dir)
            os.chmod(_dir, 777)
        return _dir

    def _create_prim(self, prim_path, stage):
        _num = 2
        split_num = prim_path.count('/') + _num
        for _ in prim_path.split('/'):
            if split_num == _num:
                break
            _m = '/'.join(prim_path.split('/')[:_num])
            _num += 1
            UsdGeom.Xform.Define(stage, _m)

    def build(self):
        frame_in, frame_out = get_frame_range.get(self.shot_name)
        stage = Usd.Stage.CreateInMemory()

        stage.SetStartTimeCode(frame_in)
        stage.SetEndTimeCode(frame_out)
        stage.SetFramesPerSecond(get_fps())
        stage.SetTimeCodesPerSecond(get_fps())

        # Create shot prim
        root_define = UsdGeom.Xform.Define(stage, "/ROOT")
        root_prim = stage.GetPrimAtPath('/ROOT')
        root_layer = stage.GetRootLayer()

        stage.SetDefaultPrim(root_prim)
        stage.GetRootLayer().documentation = \
            "Layout usd for {}".format(self.shot_name)
        Usd.ModelAPI(root_prim).SetKind(Kind.Tokens.group)

        # Add camera
        # cam_prim_file = self._get_camera_prim_files()
        # if cam_prim_file:
        #     root_layer.subLayerPaths.append(cam_prim_file)

        # Add setdress
        setdress_prim_files = self._get_setdress_prim_files()
        if setdress_prim_files:
            for _file in setdress_prim_files:
                root_layer.subLayerPaths.append(_file)

        # Add stitch clips
        stitch_files = self._get_stitch_clips_usd()
        if stitch_files:
            for _file in stitch_files:
                root_layer.subLayerPaths.append(_file)
        
        # Add sc/pc
        self.pc_grp_mapping = {}
        sc_pc_files = self._get_sc_pc_files()
        if sc_pc_files:
            for _grp_type in sc_pc_files.keys():
                _prim_path = "/ROOT/Assets/{}".format(_grp_type)
                self._create_prim(_prim_path, stage)
                for _grp_name, _data in sc_pc_files[_grp_type].items():
                    _instance_path = "/ROOT/Assets/{}/{}".format(_grp_type, _grp_name)
                    UsdGeom.Xform.Define(stage, _instance_path)

                    _usd_path = _data.get('usd_file')
                    if not _usd_path:
                        continue

                    _prim = stage.GetPrimAtPath(_instance_path)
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

        stage.GetRootLayer().Export(self.output_path)
        # print(stage.GetRootLayer().ExportToString())

        # Write layout data in json file
        self._write_json_file()

        if self.publish:
            self._update_db()

    def _write_json_file(self):
        from reveries.common.usd.pipeline import lay_json_export
        lay_json_export.export(self.output_path, self.json_path, host="houdini")

    def _update_db(self):
        from reveries.common.publish import publish_subset, \
            publish_version, \
            publish_representation, publish_latest

        # === Publish subset === #
        subset_name = 'layPrim'
        families = ['reveries.layout.usd']
        subset_id = publish_subset.publish(
            self.shot['_id'], subset_name, families,
            subsetGroup='Layout',
            task='global'
        )

        # === Publish version === #
        # dependencies = {}
        # for _sub_id, _usd_data in self.pc_grp_mapping.items():
        #     dependencies.setdefault(_usd_data['version_id'], dict()).update({
        #         'count': 1
        #     })
        version_id = publish_version.publish(
            subset_id, task='global',
            usd_data=self.pc_grp_mapping,
            dependencies=self.dependencies
        )

        # === Publish representation === #
        name = 'USD'
        reps_data = {
            'entryFileName': os.path.basename(self.output_path),
        }
        reps_id = publish_representation.publish(
            version_id, name, [self.output_path, self.json_path],
            delete_source=False, data=reps_data
        )
        if reps_id:
            print('subset name: {}\nsubset id: {}\npublish done.\n'.format(
                subset_name, subset_id))

        # === Publish latest === #
        publish_latest.publish(subset_id)

    def _get_stitch_clips_usd(self):
        stitch_files = []

        _filter = {
            'type': 'subset',
            'parent': self.shot['_id'],
            'data.families': 'reveries.stitchClips.usd',
            'data.subsetGroup': {'$nin': ['Trash Bin', 'TDtest']}
        }
        _subsets = [s for s in io.find(_filter)]
        if not _subsets:
            return []

        _stitch_usd = []
        for _subset in _subsets:
            _version = io.find_one(
                {'type': 'version', 'parent': _subset['_id'],
                 'data.add_in_step': 'layPrim'},
                sort=[("name", -1)]
            )
            if not _version:
                continue

            _file = self.pub_getter.get_files(
                _subset["_id"], key="latestFileName").get("USD", "")
            if not _file:
                _file = self.pub_getter.get_files(
                    _subset["_id"], key="entryFileName").get("USD", "")
            if os.path.exists(_file):
                stitch_files.append(_file)
                self.dependencies.setdefault(
                    str(self.pub_getter.version['_id']), dict()).update(
                        {'count': 1}
                    )
        return stitch_files

    def _get_camera_prim_files(self):
        latest_file = ''
        _filter = {
            "parent": self.shot["_id"],
            # "name": "camPrim",
            "type": "subset",
            "data.families": "reveries.camera.usd",
            'data.subsetGroup': {'$nin': ['Trash Bin', 'TDtest']}
        }
        subset_data = io.find_one(_filter)
        if subset_data:
            latest_file = self.pub_getter.get_files(
                subset_data["_id"],
                key="latestFileName").get("USD", "")
            if not latest_file:
                latest_file = self.pub_getter.get_files(
                    subset_data["_id"],
                    key="entryFileName").get("USD", "")
            self.dependencies.setdefault(
                str(self.pub_getter.version['_id']), dict()).update(
                    {'count': 1}
            )
        return latest_file

    def _get_setdress_prim_files(self):
        _filter = {
            "parent": self.shot["_id"],
            "data.families": "reveries.setdressPrim.usd",
            # "step_type": "setdress_prim",
            "type": "subset",
            'data.subsetGroup': {'$nin': ['Trash Bin', 'TDtest']}
        }
        setdress_prim_subsets = [s for s in io.find(_filter)]

        setdress_prim_files = []
        for _subset in setdress_prim_subsets:
            usd_file = self.pub_getter.get_files(
                _subset["_id"], key='entryFileName').get('USD', '')
            setdress_prim_files.append(usd_file)
            self.dependencies.setdefault(
                str(self.pub_getter.version['_id']), dict()).update(
                    {'count': 1}
                )

        return setdress_prim_files

    def _get_sc_pc_files(self):

        sc_pc_files = {}

        _filter = {
            "type": "subset", "parent": self.shot['_id'],
            "data.subsetGroup": {"$in": ["Layout"]},
            "data.families": {
                "$in": LAY_CACHE_FAMILY
            }
        }
        for subset in io.find(_filter):
            ns = usd_utils.get_group_name(subset)

            _version = io.find_one({
                "type": "version", "parent": subset["_id"]},
                sort=[("name", -1)]
            )

            # h_sg == houdini scene graph
            h_sg_name = usd_utils.get_scene_graphy_name(subset, _version)
            if not h_sg_name:
                continue

            files = self.pub_getter.get_files(
                subset['_id'],
                version=_version['name'], key='entryFileName').get('USD', '')
            if not files:
                continue

            sc_pc_files.setdefault(h_sg_name, dict()).setdefault(ns, dict()).update({
                'usd_file':  files,
                'subset': subset,
                'version': _version
            })
            self.dependencies.setdefault(
                str(self.pub_getter.version['_id']), dict()).update(
                    {'count': 1}
                )

        return sc_pc_files


def build(shot_name, output_dir=None, publish=False):
    exporter = LayoutUSDExport(shot_name, output_dir=output_dir, publish=publish)
    exporter.build()
