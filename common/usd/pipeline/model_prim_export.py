import os

from pxr import Usd, Sdf, UsdGeom

from avalon import io
from reveries.common import get_publish_files


class USDModelPrimExport(object):
    def __init__(
            self,
            model_subset_id, output_path,
            create_mode='new', publish=True, default_look_variant=None
    ):
        self.model_subset_id = model_subset_id
        self.mod_subset = io.find_one({'_id': io.ObjectId(model_subset_id)})
        self.asset = io.find_one(
            {'type': 'asset', '_id': self.mod_subset['parent']})
        self.output_path = output_path
        self.create_mode = create_mode
        self.publish = publish

        self.variant_data = {}
        self.default_look_var_key = default_look_variant

        self.dependencies = {}
        self.pub_getter = get_publish_files.GetPublishData()

    def _fix_old_data(self):
        version = io.find_one(
            {'type': 'version', 'parent': self.mod_subset['_id']}, sort=[("name", -1)])
        rps = io.find_one(
                {'parent': version['_id'], 'type': 'representation', 'name': 'USD'})

        _update = {}
        if 'geomFileName' not in list(rps['data'].keys()):
            _geom_file_name = rps['data'].get('entryFileName', None)
            if _geom_file_name in ['geom.usd', 'geom.usda']:
                _update['data.geomFileName'] = _geom_file_name

        if _update:
            io.update_many({'_id': rps['_id']}, update={'$set': _update})
            print('representation update: {}'.format(rps['_id']))

    def _get_variant_data(self):
        """
        Get variant data from asset name
        :return:
        variant_data = {
            'asset_info': {
                'lookBrick:subset_id': '63847ee9bbf0cb609c805962',
                'lookBrickBlue:subset_id': '63871fbd54c35766c85ecf65',
                'model_subset_id': '63847d30bbf0cb609c805951'
            },
            'data': {
                'geom': '../modelBrick/v013/USD/geom.usda',
                'look': {
                    'lookBrick': '../lookBrick/v002/USD/lookBrick.usda',
                    'lookBrickBlue': '../lookBrickBlue/v014/USD/lookBrickBlue.usda'
                }
            }
        }
        """
        # Get all model subset
        _filter = {
            "type": "subset",
            "parent": self.asset['_id'],
            "data.families": 'reveries.model'
        }

        # Get assign/look usd file
        lookfiles_data = {'data': {}, 'asset_info': {}}

        _info = lookfiles_data['asset_info']
        _info['model_subset_id'] = str(self.mod_subset['_id'])

        mod_ver = io.find_one(
            {'type': 'version', 'parent': self.mod_subset['_id']}, sort=[("name", -1)])
        mod_ver_top_grp_id = mod_ver['data'].get('top_grp_avalon_id', '')

        # Get model subset's usd file
        model_file = self.pub_getter.get_files(
            self.mod_subset['_id'], key="geomFileName").get("USD", "")
        if not model_file and self.create_mode == 'edit':
            self._fix_old_data()
            model_file = self.pub_getter.get_files(
                self.mod_subset['_id'],
                key="geomFileName").get("USD", "")
        self.dependencies.setdefault(
            str(self.pub_getter.version['_id']), dict()).update(
                {'count': 1}
            )

        lookfiles_data['data']['geom'] = model_file
        lookfiles_data['data']['look'] = {}

        model_all_file = self.pub_getter.get_files(
            self.mod_subset['_id'], key="allGeomFileName").get("USD", "")
        if model_all_file:
            lookfiles_data['data']['geom_all'] = model_all_file
            self.dependencies.setdefault(
                str(self.pub_getter.version['_id']), dict()).update(
                    {'count': 1}
                )

        # Take look usd
        _look_filter = {
            "type": "subset",
            "parent": self.mod_subset['parent'],
            "data.families": 'reveries.look',
            'data.subsetGroup': {"$nin": ['Trash Bin', 'TDtest']},
        }
        for _look_subset in io.find(_look_filter):
            if _look_subset['name'].lower() in ['lookrig']:
                continue
            
            _look_version = io.find_one({
                'type': 'version', 'parent': _look_subset['_id'],
                # "data.top_grp_avalon_id": mod_ver_top_grp_id
            }, sort=[("name", -1)])
            if _look_version:
                if _look_version['data'].get('top_grp_avalon_id') != mod_ver_top_grp_id:
                    continue
                look_file = self.pub_getter.get_files(
                    _look_subset['_id'],
                    version=_look_version['name'],
                    key="entryFileName").get('USD', [])
                lookfiles_data['data']['look'][_look_subset['name']] = look_file
                self.dependencies.setdefault(
                    str(self.pub_getter.version['_id']), dict()).update(
                        {'count': 1}
                    )

                _info['{}:subset_id'.format(_look_subset['name'])] = str(_look_subset['_id'])

        if not lookfiles_data:
            lookfiles_data['data']['noLook'] = [model_file]

        return lookfiles_data

    def _get_look_var_default_key(self):
        if self.default_look_var_key:
            return

        _filter = {
            'type': 'subset',
            'parent': self.asset['_id'],
            'data.families': 'reveries.usd.model_prim',
            'name': '{}Prim'.format(self.mod_subset['name'])
        }
        mod_prim_subset = io.find_one(_filter)
        if mod_prim_subset:
            _version = io.find_one({
                'type': 'version', 'parent': mod_prim_subset['_id']
            }, sort=[("name", -1)])
            if _version:
                _pre_value = _version["data"].get("default_look_variant", None)
                if _pre_value:
                    self.default_look_var_key = _pre_value
                    return

        if 'lookDefault' in self.variant_data.get('data', {}).get('look', {}):
            self.default_look_var_key = 'lookDefault'
        else:
            _keys = list(self.variant_data.get('data', {}).get('look', {}).keys())
            self.default_look_var_key = _keys[0] if _keys else None

    def _export(self, output_path, model_key='geom'):
        # Create USD file
        stage = Usd.Stage.CreateInMemory()
        root_define = UsdGeom.Xform.Define(stage, "/ROOT")

        look_variants = root_define.GetPrim(). \
            GetVariantSets().AddVariantSet("lookVariant")

        root_prim = stage.GetPrimAtPath('/ROOT')
        root_prim.SetAssetInfo(self.variant_data['asset_info'])

        _geom_path = Sdf.Reference(self.variant_data['data'].get(model_key, {}))
        root_prim.GetReferences().SetReferences([_geom_path])

        with look_variants.GetVariantEditContext():
            for _look_key, _look_file in self.variant_data['data'].get('look', {}).items():
                if not _look_file:
                    continue

                look_variants.AddVariant(_look_key)
                look_variants.SetVariantSelection(_look_key)

                with look_variants.GetVariantEditContext():
                    root_prim.GetReferences().SetReferences(
                        [Sdf.Reference(_look_file)])

                look_variants.SetVariantSelection(_look_key)

        # Set default look variant
        if self.default_look_var_key:
            look_variants.SetVariantSelection(self.default_look_var_key)

        # Set default prim
        stage.SetDefaultPrim(root_prim)

        # print(stage.GetRootLayer().ExportToString())
        stage.GetRootLayer().Export(output_path)
        print('Export modelPrim to: {}'.format(output_path))

    def export(self):
        output_all_path = ''

        # Get variant data
        self.variant_data = self._get_variant_data()
        self._get_look_var_default_key()

        # from pprint import pprint
        # pprint(self.variant_data)
        # raise

        self._export(self.output_path, model_key='geom')
        if self.variant_data['data'].get('geom_all'):
            output_all_path = self.output_path.replace('.usd', 'All.usd')
            self._export(output_all_path, model_key='geom_all')

        if self.publish:
            self._update_db([self.output_path, output_all_path])

        # region # == Start update downSubset == #
        # Update modelPrim

        # Update renderPrim

        # Update assetPrim

        # endregion

    def _update_db(self, pub_files):
        from reveries.common.publish import publish_subset, \
            publish_version, \
            publish_representation

        # === Publish subset === #
        subset_name = '{}Prim'.format(self.mod_subset['name'])
        families = ['reveries.usd.model_prim']
        subset_id = publish_subset.publish(
            self.asset['_id'], subset_name, families,
            subsetGroup='USD'
        )

        # === Publish version === #
        version_id = publish_version.publish(
            subset_id, task='global',
            default_look_variant=self.default_look_var_key,
            dependencies=self.dependencies
        )

        # === Publish representation === #
        name = 'USD'
        reps_data = {
            'entryFileName': os.path.basename(pub_files[0]),
        }
        if os.path.exists(pub_files[1]):
            reps_data.update({'allGeomFileName': os.path.basename(pub_files[1])})
        reps_id = publish_representation.publish(
            version_id, name, pub_files, delete_source=False, data=reps_data)
        if reps_id:
            # __get_version_name(version_id)
            print('subset id: {}\npublish done.\n'.format(subset_id))
            return True


def export(
        model_subset_id, output_path,
        create_mode='new', publish=True, default_look_variant=None
):
    output_dir = os.path.dirname(output_path)
    if not os.path.exists(output_dir):
        os.makedirs(output_dir)

    exporter = USDModelPrimExport(
        model_subset_id, output_path, create_mode=create_mode, publish=publish,
        default_look_variant=default_look_variant
    )
    exporter.export()
