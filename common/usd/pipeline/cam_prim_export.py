import re
import uuid
import os
import json

from pxr import Usd, Sdf, UsdGeom, Kind

from avalon import io
from reveries.common import get_fps

CAM_PRIM_NAME = 'cam_prim.usda'
CAM_JSON_NAME = 'camera.json'


class CameraPrimExport(object):
    def __init__(self, shot_name, output_dir=None, publish=False):
        self.shot = io.find_one({'type': 'asset', 'name': shot_name})

        self.output_dir = output_dir or self._get_output_dir()
        self.usd_path = r'{}/{}'.format(self.output_dir,CAM_PRIM_NAME)
        self.json_path = r'{}/{}'.format(self.output_dir,CAM_JSON_NAME)

        self.publish = publish
        self._export()

    def _get_output_dir(self):
        _dir = io.mapped_paths(r'C:/temp/usd/output_{}'.format(
            str(uuid.uuid4()).replace('-', '')[:5]))

        if not os.path.exists(_dir):
            os.makedirs(_dir)
            os.chmod(_dir, 777)
        return _dir

    def _export(self):
        self._export_usd()
        self._export_json()

        if self.publish:
            self._publish()

    def _get_camera_subsets(self):
        """
        Get camera subset information.
        :return: (dict) Camera usd file information
            variant_data = {
                'cameraDefault':
                    r'/.../v004/USD/cameraDefault.usda'
                ,
                'cameraAnimation':
                    r'/.../v004/USD/cameraDefault.usda'
            }
        """
        from reveries.common import get_publish_files

        # Get camera subset data
        _filter = {
            "type": "subset",
            "parent": self.shot['_id'],
            "data.families": "reveries.camera",
            "data.subsetGroup": {"$nin": ["Trash Bin", "TDtest"]}
        }
        cam_subset_data = [s for s in io.find(_filter)]

        variant_data = {}
        for _subset_data in cam_subset_data:
            subset_name = _subset_data['name']
            subset_id = _subset_data['_id']
            file_list = get_publish_files.get_files(subset_id).get("USD", [])

            variant_data[subset_name] = file_list[0] if file_list else ""
        return variant_data

    def _export_usd(self, ):
        from reveries.common import get_frame_range
        variant_data = self._get_camera_subsets()
        variant_key = variant_data.keys()

        stage = Usd.Stage.CreateInMemory()
        root_define = UsdGeom.Xform.Define(stage, "/ROOT")

        cam_define = UsdGeom.Xform.Define(stage, "/ROOT/Camera")
        cam_prim = stage.GetPrimAtPath("/ROOT/Camera")

        variants = cam_define.GetPrim().\
            GetVariantSets().AddVariantSet("camera_subset")

        for _key in variant_key:
            usd_file_path = variant_data.get(_key, "")

            variants.AddVariant(_key)
            variants.SetVariantSelection(_key)

            with variants.GetVariantEditContext():
                cam_prim.GetReferences().SetReferences(
                    [Sdf.Reference(usd_file_path)])

        # Set default key to cameraDefault
        default_key = ''
        for _key in variant_data.keys():
            match = re.findall('(\S+default)', _key.lower())
            if match:
                default_key = _key
        default_key = default_key or list(variant_data.keys())[0]
        variants.SetVariantSelection(default_key)

        # Set default prim
        root_prim = stage.GetPrimAtPath('/ROOT')
        stage.SetDefaultPrim(root_prim)
        Usd.ModelAPI(root_prim).SetKind(Kind.Tokens.group)


        # Set frame range
        frame_in, frame_out = get_frame_range.get(self.shot['name'])
        stage.SetStartTimeCode(frame_in)
        stage.SetEndTimeCode(frame_out)
        stage.SetFramesPerSecond(get_fps())
        stage.SetTimeCodesPerSecond(get_fps())

        # print(stage.GetRootLayer().ExportToString())
        stage.GetRootLayer().Export(self.usd_path)

    def _export_json(self):
        from reveries.common.usd.get_asset_info import GetAssetInfo

        asset_obj = GetAssetInfo(usd_file=self.usd_path)
        asset_info_data = asset_obj.asset_info

        with open(self.json_path, 'w') as f:
            json.dump(asset_info_data, f, ensure_ascii=False, indent=4)

    def _publish(self):
        from reveries.common.publish import publish_subset, \
            publish_version, \
            publish_representation, publish_latest

        # === Publish subset === #
        subset_name = 'camPrim'
        families = ['reveries.camera.usd']
        subset_id = publish_subset.publish(
            self.shot['_id'], subset_name, families,
            subsetGroup='Layout',
            task='global'
        )

        # === Publish version === #
        version_id = publish_version.publish(subset_id, task='global')

        # === Publish representation === #
        name = 'USD'
        reps_data = {
            'entryFileName': os.path.basename(self.usd_path),
        }
        reps_id = publish_representation.publish(
            version_id, name, [self.usd_path, self.json_path],
            delete_source=False, data=reps_data
        )
        if reps_id:
            print('subset name: {}\nsubset id: {}\npublish done.\n'.format(
                subset_name, subset_id))

        # === Publish latest === #
        publish_latest.publish(subset_id)

    @classmethod
    def export(cls, shot_name, output_dir=None, publish=False):
        cls(shot_name, output_dir=output_dir, publish=publish)
