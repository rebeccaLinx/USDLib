import os
import time
import uuid

from avalon import io
from reveries.common import get_fps
from reveries.common import get_publish_files

CROWD_PRIM_NAME = 'crowd_prim.usda'


class CrowdPrimExport(object):
    def __init__(self, shot_name, output_dir=None, publish=False):

        self.output_dir = output_dir or self._get_output_dir()
        self.output_path = r'{}/{}'.format(self.output_dir, CROWD_PRIM_NAME)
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

    def _get_layer_usd(self):
        from reveries.common import path_resolver

        # Get setdress layer usd file
        _filter = {
            "type": "subset",
            "parent": self.shot['_id'],
            "data.families": "reveries.crowd.usd",
            'data.subsetGroup': {'$nin': ['Trash Bin', 'TDtest']}
        }
        fx_data = [s for s in io.find(_filter)]

        crowd_usd_files = {}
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

                    crowd_usd_files[subset_name] = {
                        "usd_type": usd_type,
                        "file": _file
                    }

        return crowd_usd_files

    def _get_file_default_prim(self, file_path):
        from pxr import Usd

        stage = Usd.Stage.Open(file_path)
        return stage.GetDefaultPrim()

    def _export(self):
        from pxr import Usd, Sdf, UsdGeom, Kind

        crowd_usd_files = self._get_layer_usd()
        # print('stitch_usd_files: ', stitch_usd_files)

        # Generate usd file
        stage = Usd.Stage.CreateInMemory()
        root_layer = stage.GetRootLayer()

        UsdGeom.Xform.Define(stage, "/ROOT")
        root_prim = stage.GetPrimAtPath('/ROOT')
        stage.SetDefaultPrim(root_prim)
        Usd.ModelAPI(root_prim).SetKind(Kind.Tokens.group)

        for _subset_name, _data in crowd_usd_files.items():
            root_layer.subLayerPaths.append(_data["file"])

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
        subset_name = 'crowdPrim'
        families = ['reveries.crowdPrim.usd']
        subset_id = publish_subset.publish(
            self.shot['_id'], subset_name, families,
            subsetGroup='Crowd', task='crowdFX'
        )

        # === Publish version === #
        version_id = publish_version.publish(
            subset_id, task='crowdFX',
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
