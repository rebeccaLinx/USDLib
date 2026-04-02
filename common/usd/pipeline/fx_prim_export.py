import os
import time
import uuid

from pxr import Usd, Sdf, UsdGeom

from avalon import io
from reveries.common import get_fps
from reveries.common import get_publish_files

FX_PRIM_NAME = 'fx_prim.usda'


class FxPrimExport(object):
    def __init__(self, shot_name, output_dir=None, publish=False):

        self.output_dir = output_dir or self._get_output_dir()
        self.output_path = r'{}/{}'.format(self.output_dir, FX_PRIM_NAME)
        self.shot_name = shot_name
        self.publish = publish

        # Get shot id
        _filter = {"type": "asset", "name": self.shot_name}
        self.shot = io.find_one(_filter)

        self._export()

    def _get_output_dir(self):
        _dir = io.mapped_paths(
            r'Q:/TEMP/_tool_data/{}/usd/usd_export_{}'.format(
                time.strftime("%Y%m%d"),
                str(uuid.uuid4()).replace('-', '')[:10]
            )
        )
        if not os.path.exists(_dir):
            os.makedirs(_dir)
            os.chmod(_dir, 777)
        return _dir

    def _get_fx_layer_usd(self):
        from reveries.common import path_resolver

        # Get setdress layer usd file
        _filter = {
            "type": "subset",
            "parent": self.shot['_id'],
            "data.families": "reveries.fx.layer_prim",
            'data.subsetGroup': {'$nin': ['Trash Bin', 'TDtest']}
        }
        fx_data = [s for s in io.find(_filter)]

        fx_usd_files = {}
        if fx_data:
            for _data in fx_data:
                if _data["data"].get("subsetGroup", "") == "Trash Bin":
                    continue

                _file = get_publish_files.get_files(
                    _data["_id"],
                    key="entryFileName").get("USD", "")
                if _file:
                    resolver_obj = path_resolver.PathResolver(file_path=_file)
                    subset_name = resolver_obj.subset_name
                    version_data = resolver_obj.get_version_data()
                    usd_type = version_data.get("data", {}).get("usd_type", "")

                    fx_usd_files[subset_name] = {
                        "usd_type": usd_type,
                        "file": _file
                    }

        return fx_usd_files

    def _get_stitch_clips_usd(self):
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
                 'data.add_in_step': 'fxPrim'},
                sort=[("name", -1)]
            )
            if _version:
                _stitch_usd.append(_subset)
        return _stitch_usd

    def _get_file_default_prim(self, file_path):
        stage = Usd.Stage.Open(file_path)
        return stage.GetDefaultPrim()
    
    def _create_prim(self, prim_path, stage):
        _num = 2
        split_num = prim_path.count('/') + _num
        for _ in prim_path.split('/'):
            if split_num == _num:
                break
            _m = '/'.join(prim_path.split('/')[:_num])
            _num += 1
            UsdGeom.Xform.Define(stage, _m)

    def _export(self):
        fx_usd_files = self._get_fx_layer_usd()
        stitch_usd_files = self._get_stitch_clips_usd()
        # print('stitch_usd_files: ', stitch_usd_files)

        # Generate usd file
        stage = Usd.Stage.CreateInMemory()
        root_layer = stage.GetRootLayer()

        UsdGeom.Xform.Define(stage, "/ROOT")
        root_prim = stage.GetPrimAtPath('/ROOT')
        stage.SetDefaultPrim(root_prim)

        for _subset_name, _data in fx_usd_files.items():
            # Create sublayer
            if _data["usd_type"] == "Sublayer":
                root_layer.subLayerPaths.append(_data["file"])

            # Create reference
            elif _data["usd_type"] == "Reference":
                prim_path = "/ROOT/FX/{}".format(_subset_name)
                self._create_prim(prim_path, stage)
                UsdGeom.Xform.Define(stage, prim_path)

                file_default_prim = self._get_file_default_prim(_data["file"])
                _prim = stage.GetPrimAtPath(prim_path)
                if file_default_prim.GetPrimPath():
                    _prim.GetReferences().AddReference(
                        assetPath=_data["file"],
                        primPath=file_default_prim.GetPrimPath()
                    )
                else:
                    _prim.GetReferences().SetReferences(
                        [Sdf.Reference(_data["file"])]
                    )
            else:
                print("{}: Can't found usd type in publish data. "
                      "Skip it.".format(_subset_name))

        if stitch_usd_files:
            for _subset in stitch_usd_files:
                _file = get_publish_files.get_files(
                    _subset["_id"], key="latestFileName").get("USD", "")
                if not _file:
                    _file = get_publish_files.get_files(
                        _subset["_id"], key="entryFileName").get("USD", "")
                if os.path.exists(_file):
                    root_layer.subLayerPaths.append(_file)

        stage.SetFramesPerSecond(get_fps())
        stage.SetTimeCodesPerSecond(get_fps())

        stage.GetRootLayer().Export(self.output_path)
        # print(stage.GetRootLayer().ExportToString())

        if self.publish:
            self._do_publish()

    def _do_publish(self):
        from reveries.common.publish import publish_subset, \
            publish_version, \
            publish_representation, publish_latest

        # === Publish subset === #
        subset_name = 'fxPrim'
        families = ['reveries.fx.usd']
        subset_id = publish_subset.publish(
            self.shot['_id'], subset_name, families,
            subsetGroup='FX'
        )

        # === Publish version === #
        version_id = publish_version.publish(
            subset_id, task='FX',
            # version_name=1
        )

        # === Publish representation === #
        name = 'USD'
        reps_data = {
            'entryFileName': os.path.basename(self.output_path),
        }
        reps_id = publish_representation.publish(
            version_id, name, [self.output_path], delete_source=False,
            data=reps_data)
        if reps_id:
            print('subset name: {}\nsubset id: {}\npublish done.\n'.format(
                subset_name, subset_id))

        # === Publish latest === #
        publish_latest.publish(subset_id)

        return True

    @classmethod
    def export(cls, shot_name, output_dir=None, publish=False):
        cls(shot_name, publish=publish, output_dir=output_dir)
