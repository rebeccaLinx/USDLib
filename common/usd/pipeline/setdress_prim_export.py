import os
import uuid
import json

from avalon import io

from reveries.common import get_publish_files
from reveries.common import get_fps

SETDRESSPRIM_FILE_NAME = 'setdress_prim.usda'


class SetDressPrimExport(object):
    def __init__(self, shot_name, output_dir=None, publish=False, setdress_to_export=[]):
        self.output_dir = output_dir or self._get_output_dir()
        self.output_path = r'{}/{}'.format(
            self.output_dir, SETDRESSPRIM_FILE_NAME)
        self.shot_name = shot_name
        self.publish = publish
        self.json_path = r'{}/setdress.json'.format(self.output_dir)
        self.setdress_to_export = setdress_to_export

        # Get shot id
        _filter = {"type": "asset", "name": self.shot_name}
        self.shot = io.find_one(_filter)

        self.dependencies = {}
        self.pub_getter = get_publish_files.GetPublishData()

        self._export()

    def _get_output_dir(self):
        _dir = io.mapped_paths(r'C:/temp/usd_test_{}'.format(
            str(uuid.uuid4()).replace('-', '')[:5]))

        if not os.path.exists(_dir):
            os.makedirs(_dir)
            os.chmod(_dir, 777)
        return _dir

    def _get_setdress_layer_usd(self):
        # Get setdress layer usd file
        _filter = {
            "type": "subset",
            "parent": self.shot["_id"],
            "data.families": "reveries.setdress.usd",
            'data.subsetGroup': {'$nin': ['Trash Bin', 'TDtest']}
        }
        setdress_datas = [s for s in io.find(_filter)]

        #  filter and reorder setdress datas
        if self.setdress_to_export:
            _tmp_datas = {}
            for _setdress_data in setdress_datas:
                _tmp_datas[_setdress_data["name"]] = _setdress_data

            setdress_datas = []
            for setdress_name in self.setdress_to_export:
                if setdress_name in _tmp_datas:
                    setdress_datas.append(_tmp_datas[setdress_name])

        setdress_usd_files = []
        if setdress_datas:
            for _setdress_data in setdress_datas:
                publish_files = self.pub_getter.get_files(
                    _setdress_data['_id'], key='entryFileName')
                usd_file = publish_files.get('USD', '')

                if not usd_file:
                    continue

                setdress_usd_files.append(usd_file)
                self.dependencies.setdefault(
                    str(self.pub_getter.version['_id']), dict()).update(
                        {'count': 1}
                    )

        return setdress_usd_files

    def _get_lay_setup_file(self):
        _filter = {
            "type": "subset",
            "parent": self.shot["_id"],
            "data.families": "reveries.layoutSetup.usd",
            'data.subsetGroup': {'$nin': ['Trash Bin', 'TDtest']}
        }
        subset = io.find_one(_filter)
        if not subset:
            return None

        publish_file = self.pub_getter.get_files(subset['_id']).get('USD', [])

        return publish_file[0] if publish_file else None

    def _get_pc_layer_usd(self):
        files_data = []

        _filter = {
            "type": "subset",
            "parent": self.shot["_id"],
            "data.families": "reveries.pointcache.usd",
            'data.subsetGroup': {'$nin': ['Trash Bin', 'TDtest']}
        }
        pc_datas = [s for s in io.find(_filter)]
        if pc_datas:
            for _pc_data in pc_datas:
                if not _pc_data['data'].get('subsetGroup').startswith('Layout'):
                    continue
                publish_files = self.pub_getter.get_files(
                    _pc_data['_id'], key='entryFileName')
                usd_file = publish_files.get('USD', '')
                if not usd_file:
                    continue
                files_data.append([_pc_data['name'], usd_file])
                self.dependencies.setdefault(
                    str(self.pub_getter.version['_id']), dict()).update(
                        {'count': 1}
                    )

        return files_data

    def _create_prim(self, stage, prim_path):
        from pxr import UsdGeom
        _num = 2
        split_num = prim_path.count('/') + _num
        for _ in prim_path.split('/'):
            if split_num == _num:
                break
            _m = '/'.join(prim_path.split('/')[:_num])
            _num += 1
            UsdGeom.Xform.Define(stage, _m)

    def _export(self):
        from pxr import Usd, UsdGeom, Sdf

        lay_setup_file = self._get_lay_setup_file()
        setdress_usd_files = self._get_setdress_layer_usd()
        # pc_usd_data = self._get_pc_layer_usd()

        # Generate usd file
        stage = Usd.Stage.CreateInMemory()
        root_layer = stage.GetRootLayer()

        if lay_setup_file:
            root_layer.subLayerPaths.append(lay_setup_file)

        for _file in setdress_usd_files:
            root_layer.subLayerPaths.append(_file)

        # if pc_usd_data:
        #     env_path = '/ROOT/Environment/pc'
        #     self._create_prim(stage, env_path)
        #     # env_prim = stage.GetPrimAtPath(env_path)
        #     for _file_data in pc_usd_data:
        #         _name = _file_data[0].strip('pointcache.').replace('.', '_')
        #         _file = _file_data[1]

        #         _prim_path = r'{}/{}'.format(env_path, _name)
        #         UsdGeom.Xform.Define(stage, _prim_path)
        #         _prim = stage.GetPrimAtPath(_prim_path)
        #         _prim.GetReferences().SetReferences([Sdf.Reference(_file)])

        UsdGeom.Xform.Define(stage, "/ROOT")
        root_prim = stage.GetPrimAtPath('/ROOT')
        stage.SetDefaultPrim(root_prim)

        stage.SetFramesPerSecond(get_fps())
        stage.SetTimeCodesPerSecond(get_fps())

        stage.GetRootLayer().Export(self.output_path)
        # print(stage.GetRootLayer().ExportToString())

        if self.publish:
            self._write_json_file()
            self._update_db()

    def _write_json_file(self):
        from reveries.common.usd.get_asset_info import GetAssetInfo

        order_dict = {}
        if self.setdress_to_export:
            i = 0
            for setdress_name in self.setdress_to_export:
                order_dict[setdress_name] = i
                i += 1

        asset_obj = GetAssetInfo(usd_file=self.output_path, order_dict=order_dict)
        asset_info_data = asset_obj.asset_info

        with open(self.json_path, 'w') as f:
            json.dump(asset_info_data, f, ensure_ascii=False, indent=4)

    def _update_db(self):
        from reveries.common.publish import publish_subset, \
            publish_version, \
            publish_representation

        # === Publish subset === #
        subset_name = 'setdressPrim'
        families = ['reveries.setdressPrim.usd']
        subset_id = publish_subset.publish(
            self.shot['_id'], subset_name, families,
            subsetGroup='Layout'
        )

        # === Publish version === #
        version_id = publish_version.publish(
            subset_id, task='setdressing',
            dependencies=self.dependencies
            # version_name=v_name,
        )

        # === Publish representation === #
        name = 'USD'
        reps_data = {
            'entryFileName': os.path.basename(self.output_path),
        }
        files = [self.output_path]
        if os.path.exists(self.json_path):
            files.append(self.json_path)
            reps_data['assetInfoFileName'] = os.path.basename(self.json_path)
        reps_id = publish_representation.publish(
            version_id, name, files, delete_source=False,
            data=reps_data)
        if reps_id:
            print('subset name: {}\nsubset id: {}\npublish done.\n'.format(
                subset_name, subset_id))
            return True

    @classmethod
    def export(
            cls, shot_name,
            output_dir=None, publish=False, setdress_to_export=[]
    ):
        cls(
            shot_name,
            output_dir=output_dir, publish=publish,
            setdress_to_export=setdress_to_export
        )
