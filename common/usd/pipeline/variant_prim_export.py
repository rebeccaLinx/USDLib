import os
import uuid
from pxr import Usd, Sdf, UsdGeom

from avalon import io
from reveries.common import get_publish_files
from reveries.common import get_fps

VARIANT_FILE_NAME = '{asset_name}_variant_prim.usda'
MAIN_VARIANT_SUBSET_NAME = '{asset_name}_variant'


class ExportVariantUSD(object):
    def __init__(
            self, asset_name, output_path=None, publish=False,
            # add_variant=None, remove_variant=None,
    ):
        self.publish = publish
        self.asset = io.find_one({'type': 'asset', 'name': asset_name})
        self.out_path = output_path
        # self.add_variant = add_variant or []
        # self.remove_variant = remove_variant or []
        self.subset_name = MAIN_VARIANT_SUBSET_NAME.format(
            asset_name=self.asset['name'])
        self.subset = None

    # def _bk_get_active_subset(self):
    #     # Get previous data
    #     _filter = {
    #         'type': 'subset', 'name': self.subset_name,
    #         'parent': self.asset['_id'],
    #         "data.subsetGroup": {"$nin": ["Trash Bin", "TDtest"]}
    #     }
    #     self.subset = io.find_one(_filter)
    #     if not self.subset:
    #         return self.add_variant
    #     latest_version = io.find_one(
    #         {'type': 'version', 'parent': self.subset['_id']}, sort=[("name", -1)])
    #
    #     previous_subset = latest_version['data'].get('variant_subset', [])
    #     _pre_active_subsets = []
    #
    #     if not self.add_variant and not self.remove_variant:
    #         _pre_active_subsets = previous_subset
    #     elif not self.remove_variant:
    #         _pre_active_subsets = list(set(previous_subset + self.add_variant))
    #     else:
    #         for _rm_subset in self.remove_variant:
    #             if _rm_subset in previous_subset:
    #                 previous_subset.remove(_rm_subset)
    #         _pre_active_subsets = previous_subset
    #
    #     # Check subset not in trash bin
    #     active_subsets = []
    #     for _subset in _pre_active_subsets:
    #         _filter = {
    #             'name': _subset,
    #             'type': 'subset',
    #             'parent': self.asset['_id'],
    #             "data.subsetGroup": {"$nin": ["Trash Bin", "TDtest"]}
    #         }
    #         if io.find_one(_filter):
    #             active_subsets.append(_subset)
    #     return active_subsets

    def _get_variant_data(self):
        _files = []
        _filter = {
            'type': 'subset',
            'parent': self.asset['_id'],
            "data.subsetGroup": {"$nin": ["Trash Bin", "TDtest"]},
            'name': {'$regex': "_variant_"}
        }
        for _subset in io.find(_filter):
            if not _subset:
                continue
            publish_file = get_publish_files.get_files(
                _subset['_id'], key='entryFileName').get('USD')
            if publish_file:
                _files.append((_subset['name'], publish_file))

        variant_data = {
            'files_data': _files,
        }

        return variant_data

    def do_export(self):
        variant_data = self._get_variant_data()
        print('variant_data: ', variant_data)

        # region Generate USD
        stage = Usd.Stage.CreateInMemory()

        root_define = UsdGeom.Xform.Define(stage, "/ROOT")
        root_prim = stage.GetPrimAtPath("/ROOT")
        variants = root_define.GetPrim(). \
            GetVariantSets().AddVariantSet("{}_variant".format(self.asset['name']))

        for _file_data in variant_data['files_data']:
            _key = _file_data[0]
            _file = _file_data[1]

            variants.AddVariant(_key)
            variants.SetVariantSelection(_key)

            with variants.GetVariantEditContext():
                root_prim.GetReferences().SetReferences([Sdf.Reference(_file)])

        stage.SetDefaultPrim(root_prim)
        stage.SetFramesPerSecond(get_fps())
        stage.SetTimeCodesPerSecond(get_fps())
        # endregion

        # print(stage.GetRootLayer().ExportToString())
        stage.GetRootLayer().Export(self.out_path)

        if self.publish:
            self._do_publish()

    def _do_publish(self):
        from reveries.common.publish import publish_subset, \
            publish_version, \
            publish_representation, publish_latest

        # === Publish subset === #
        families = ['reveries.usd.variant']
        subset_id = publish_subset.publish(
            self.asset['_id'], self.subset_name, families,
        )

        # === Publish version === #
        version_id = publish_version.publish(
            subset_id, task='global',
            # variant_subset=self.active_subset
        )

        # === Publish representation === #
        name = 'USD'
        reps_data = {
            'entryFileName': os.path.basename(self.out_path),
        }
        reps_id = publish_representation.publish(
            version_id, name, [self.out_path], delete_source=False,
            data=reps_data)
        if reps_id:
            print('subset name: {}\nsubset id: {}\npublish done.\n'.format(
                self.subset_name, subset_id))

        # === Publish latest === #
        publish_latest.publish(subset_id)
        return True


def export(
        asset_name, output_path=None, publish=False,
        # remove_variant=None, add_variant=None
):
    assert asset_name, 'Please give asset/shot name'

    # if add_variant and not isinstance(add_variant, list):
    #     add_variant = list(add_variant)
    # if remove_variant and not isinstance(remove_variant, list):
    #     remove_variant = list(remove_variant)

    # region Check output path
    if not output_path:
        _uuid = str(uuid.uuid4())[:7]
        output_path = r'C:/temp/temp_{}/{}_variant_prim.usda'.format(
            _uuid, asset_name)
    output_dir = os.path.dirname(output_path)
    if not os.path.exists(output_dir):
        os.mkdir(output_dir)
        os.chmod(output_dir, 777)
    # endregion

    exporter = ExportVariantUSD(
        asset_name,
        output_path=output_path,
        # add_variant=add_variant,
        # remove_variant=remove_variant,
        publish=publish
    )
    exporter.do_export()
