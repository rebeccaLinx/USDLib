
import os
import time
import getpass

from pprint import pprint
from pxr import Usd, Sdf, UsdGeom

from avalon import io
from reveries.common import get_publish_files
from reveries.common.usd import utils as usd_utils
from reveries.common.usd.pipeline import get_asset_info_data


class AssetPrePrimUSDExport(object):
    def __init__(
            self, asset_name, output_path,
            default_mod_variant=None, prim_type='render', publish=True
    ):
        self.asset_name = asset_name
        self.asset = io.find_one({'name': self.asset_name, 'type': 'asset'})
        self.output_path = output_path

        self.default_mod_variant = default_mod_variant
        self.prim_type = prim_type
        self.publish = publish

        self.pub_getter = get_publish_files.GetPublishData()
        self.dependencies = {}

    def __get_lod_names(self, name):
        def __first_upper(_asset_name):
            return "".join(
                [word[0].upper() + word[1:] for word in _asset_name.split("_")])

        _type = ['low', 'mid']

        _all_name = []
        for _t in _type:
            _tmp = '{}{}'.format(name, _t)
            _all_name.append(_tmp)

            _tmp = '{}{}'.format(name, __first_upper(_t))
            _all_name.append(_tmp)

            _tmp = '{}_{}'.format(name, _t)
            _all_name.append(_tmp)

            _tmp = '{}_{}'.format(name, __first_upper(_t))
            _all_name.append(_tmp)

        if name in ['modelDefault']:
            _all_name += [
                'modelLow', 'modelMid', 'modelMiddle',
                'model_Low', 'model_Mid', 'model_Middle',
                'model_low', 'model_mid', 'model_middle',
                'modelPolyLow'
            ]

        return list(set(_all_name))

    def __get_model_prim(self, subset):
        if subset.get('lod_type', '') in ['low', 'mid'] \
                and 'src_sub_name' in subset:
            _name = subset['src_sub_name']
        else:
            _name = subset['name']

        _filter = {
            "type": "subset",
            "parent": subset['parent'],
            "data.families": 'reveries.usd.model_prim',
            "name": "{}Prim".format(_name),
            "data.subsetGroup": {"$nin": ["Trash Bin", "TDtest", "not2Client"]},
        }
        return io.find_one(_filter)

    def _get_variant_data(self):
        """
        Get variant data from asset name
        :param asset_name: str. Asset name. eg.'HanMaleA'
        :return:
        variant_data = {
            'modelDefault': {
                'asset_info': {},
                'data': {
                    'high': '.../USD/modelDefault.usda',
                    'low': '.../USD/modelLow.usda'
                },
                'lod_subsets': {'modelLow': {'lod_type': 'low'}}
            },
            'modelClothes': {}
        }
        """

        # Get all model subset
        _filter = {
            "type": "subset",
            "parent": self.asset['_id'],
            "data.families": 'reveries.model',
            'data.subsetGroup': {"$nin": ['Trash Bin', 'TDtest']},
        }

        # Commit below code. Artist won't use proxy variant in current pipeline
        # import re
        # for subset in io.find(_filter):
        #     regex = re.compile("^.*?(?<!Proxy)$")
        #     _subset_name = subset['name']
        #     if regex.search(_subset_name):
        #         variant_key.append(_subset_name)

        # Get assign/look usd file
        variant_data = {}
        _src_model_data = []

        for _src_model in [subset for subset in io.find(_filter)]:
            _sub_name = _src_model['name']
            lod_type = _src_model.get('lod_type') or next((elem for elem in ['low', 'mid'] if elem in _sub_name.lower()), 'high')
            _src_model['lod_type'] = lod_type
            if lod_type not in ['low', 'mid']:
                _src_model_data.append(_src_model)
            elif _sub_name in ['modelLowCombine']:  # Special name for BTI
                _src_model_data.append(_src_model)
            elif _sub_name in ['modelLowfx']:  # Special name for 96
                _src_model_data.append(_src_model)

        if not _src_model_data:
            for _src_model in [subset for subset in io.find(_filter)]:
                _sub_name = _src_model['name']
                lod_type = _src_model.get('lod_type') or next((elem for elem in ['low', 'mid'] if elem in _sub_name.lower()), 'high')
                _src_model['lod_type'] = lod_type

                _src_model['src_sub_name'] = _sub_name
                _src_model['name'] = 'modelDefault'
                _src_model_data.append(_src_model)
        for _src_model in _src_model_data:
            _sub_name = _src_model['name']
            lod_type = _src_model.get('lod_type')

            _mod_prim_subset = self.__get_model_prim(_src_model)
            if not _mod_prim_subset:
                print('-- !! -- Warning: {} no modelPrim published.\n'.format(_sub_name))
                continue

            variant_data[_src_model['name']] = {}
            usd_file = self.pub_getter.get_files(
                _mod_prim_subset['_id'], key="entryFileName").get("USD", "")
            variant_data[_src_model['name']] = {
                'data': {lod_type: usd_file},
                'asset_info': {}, 'lod_subsets': {}
            }
            self.dependencies.setdefault(
                str(self.pub_getter.version['_id']), dict()).update(
                    {'count': 1}
                )

            # all model(high model) info
            all_model_file = self.pub_getter.get_files(
                _mod_prim_subset['_id'], key="allGeomFileName").get("USD", "")
            if all_model_file:
                variant_data[_src_model['name']]['data'].update(
                    {'all': all_model_file}
                )

            # region === Get lod by subset == #
            _lod_subsets = self._get_lod_by_subset(_src_model)
            for _lod_sub in _lod_subsets:
                _lod_mod_prim_subset = self.__get_model_prim(_lod_sub)
                if not _lod_mod_prim_subset:
                    print('-- !! -- Warning: {} no modelPrim published.\n'.format(
                        _lod_sub['name']))
                    continue
                usd_file = self.pub_getter.get_files(_lod_mod_prim_subset['_id'], key="entryFileName").get( "USD", "")
                variant_data[_src_model['name']]['data'][_lod_sub['lod_type']] = usd_file
                variant_data[_src_model['name']]['lod_subsets'].setdefault(
                    _lod_sub['name'], dict()).update({
                        'lod_type': _lod_sub['lod_type'],
                        '_id': _lod_sub['_id']
                    })
                self.dependencies.setdefault(
                    str(self.pub_getter.version['_id']), dict()).update(
                        {'count': 1}
                    )
                # Check all model
                lod_all_model_file = self.pub_getter.get_files(
                    _lod_mod_prim_subset['_id'], key="allGeomFileName").get("USD", "")
                if lod_all_model_file:
                    variant_data[_src_model['name']]['data'].update(
                        {'all_{}'.format(_lod_sub['lod_type']): lod_all_model_file}
                    )
                    self.dependencies.setdefault(
                        str(self.pub_getter.version['_id']), dict()).update(
                            {'count': 1}
                        )
            # endregion

            # region === Get lod by asset == #
            _lod_subsets = self._get_lod_by_asset()
            for _lod_sub in _lod_subsets:
                _lod_mod_prim_subset = self.__get_model_prim(_lod_sub)
                if not _lod_mod_prim_subset:
                    print('-- !! -- Warning: {} no modelPrim published.\n'.format(_lod_sub['name']))
                    continue
                usd_file = self.pub_getter.get_files(
                    _lod_mod_prim_subset['_id'],
                    key="entryFileName").get("USD", "")
                variant_data[_src_model['name']]['data'][_lod_sub['lod_type']] = usd_file
            # endregion

        return variant_data

    def _get_lod_by_subset(self, high_mod_subset):
        _all_lod_subsets = self.__get_lod_names(high_mod_subset['name'])
        _subsets = []

        for _sub_name in _all_lod_subsets:
            _filter = {
                'type': 'subset',
                'name': _sub_name,
                'parent': high_mod_subset['parent'],
                'data.subsetGroup': {'$nin': ['Trash Bin', 'TDtest']}
            }
            _subset = io.find_one(_filter)
            if not _subset:
                continue
            _subset['lod_type'] = next((elem for elem in ['low', 'mid'] if elem in _subset['name'].lower()), 'high')
            _subsets.append(_subset)
        return _subsets

    def _get_lod_by_asset(self):

        _all_as_name = self.__get_lod_names(self.asset_name)

        _subsets = []
        for _as_name in _all_as_name:
            _filter = {
                'type': 'asset',
                'name': _as_name
            }
            _asset = io.find_one(_filter)
            if not _asset:
                continue
            _subset_filter = {
                "type": "subset",
                "parent": _asset['_id'],
                "data.families": 'reveries.model'
            }
            _subset = io.find_one(_subset_filter)
            if _subset:
                _subset['lod_type'] = next((elem for elem in ['low', 'mid'] if elem in _asset['name'].lower()), 'high')
                _subsets.append(_subset)
        return _subsets

    def export(self):
        # Get variant data
        variant_data = self._get_variant_data()

        as_type = self.asset.get('asset_type', '')

        # pprint(variant_data)
        # print('\n\n')

        # if as_type.lower() in ['setdressing', 'setdress']:
        #     self._setdress_export(variant_data)
        # else:
        self._other_type_export(variant_data)

        if self.publish:
            self.__update_db(variant_data)

    def _setdress_export(self, variant_data):
        # Create USD file
        stage = Usd.Stage.CreateInMemory()

        for _model_key, look_data in variant_data.items():
            _root_define = UsdGeom.Xform.Define(
                stage, "/ROOT/{}".format(_model_key))
            _root_prim = stage.GetPrimAtPath("/ROOT/{}".format(_model_key))

            if not look_data:
                continue

            asset_info = look_data.get('asset_info', {})
            lod_variants = _root_define.GetPrim(). \
                GetVariantSets().AddVariantSet("switchLOD")
            for _lod_type, _file in look_data.get('data', {}).items():
                _root_prim.GetPrim().SetAssetInfo(asset_info)
                lod_variants.AddVariant(_lod_type)
                lod_variants.SetVariantSelection(_lod_type)

                with lod_variants.GetVariantEditContext():
                    # _root_prim.GetReferences().SetReferences([Sdf.Reference(_file)])
                    _root_prim.GetPayloads().AddPayload(Sdf.Payload(_file))
            if 'high' in look_data.get('data', {}):
                lod_variants.SetVariantSelection('high')

        # Set default prim
        root_prim = stage.GetPrimAtPath('/ROOT')
        stage.SetDefaultPrim(root_prim)

        # print(stage.GetRootLayer().ExportToString())
        stage.GetRootLayer().Export(self.output_path)

    def _get_default_mod_variant(self, variant_data):
        def _get_lod_info(key):
            if key in list(variant_data.keys()) and 'high' in list(variant_data.get(key, {}).get('data', {}).keys()):
                return '{}:high'.format(key)
            else:
                for _high_mod, _data in variant_data.items():
                    if key in list(_data.get('lod_subsets', {}).keys()):
                        return '{}:{}'.format(
                            _high_mod,
                            _data['lod_subsets'][key]['lod_type']
                        )
                else:
                    # No modelDefault publish
                    for _high_mod, _data in variant_data.items():
                        return '{}:{}'.format(_high_mod, list(_data['data'].keys())[0])

        if self.default_mod_variant:
            return _get_lod_info(self.default_mod_variant)

        # Check previous version
        _filter = {
            "type": "subset",
            "parent": self.asset['_id'],
            "data.families": 'reveries.usd.pre_prim',
        }
        _subset = io.find_one(_filter)
        if _subset:
            _version = io.find_one({
                'type': 'version', 'parent': _subset['_id']
            }, sort=[("name", -1)])
            if _version:
                _pre_value = _version["data"].get("default_model_variant", '')
                if ':' in _pre_value:
                    return _pre_value
                elif _pre_value:
                    return _get_lod_info(_pre_value)

        if 'modelDefault' in list(variant_data.keys()) \
                and 'high' in list(variant_data.get('modelDefault', {}).get('data', {}).keys()):
            return 'modelDefault:high'
        else:
            _name = list(variant_data.keys())[0]
            return _get_lod_info(_name)

    def _other_type_export(self, variant_data):
        # Create USD file
        stage = Usd.Stage.CreateInMemory()
        root_define = UsdGeom.Xform.Define(stage, "/ROOT")

        mod_variants = root_define.GetPrim().\
            GetVariantSets().AddVariantSet("modelVariant")

        for _model_key, look_data in variant_data.items():
            mod_variants.AddVariant(_model_key)
            mod_variants.SetVariantSelection(_model_key)

            if not look_data:
                continue

            _root_define = UsdGeom.Xform.Define(stage, "/ROOT".format(_model_key))
            _root_prim = stage.GetPrimAtPath("/ROOT".format(_model_key))

            with mod_variants.GetVariantEditContext():
                asset_info = look_data.get('asset_info', {})
                if asset_info:
                    _root_prim.GetPrim().SetAssetInfo(asset_info)

                for _lod_type, _file in look_data.get('data', {}).items():
                    # scope_prim = UsdGeom.Scope.Define(stage, self.scope)
                    lod_variants = _root_define.GetPrim(). \
                        GetVariantSets().AddVariantSet("switchLOD")
                    lod_variants.AddVariant(_lod_type)
                    lod_variants.SetVariantSelection(_lod_type)

                    with lod_variants.GetVariantEditContext():
                        # _root_prim.GetReferences().SetReferences([Sdf.Reference(_file)])
                        _root_prim.GetPayloads().AddPayload(Sdf.Payload(_file))
                if 'high' in look_data.get('data', {}):
                    lod_variants.SetVariantSelection('high')

        # Set default model variant
        self.default_mod_variant = self._get_default_mod_variant(variant_data)
        model_key = self.default_mod_variant.split(':')[0]
        model_lod = self.default_mod_variant.split(':')[1]

        mod_variants.SetVariantSelection(model_key)
        _root_define = UsdGeom.Xform.Define(stage, "/ROOT".format(model_key))
        with mod_variants.GetVariantEditContext():
            lod_variants = _root_define.GetPrim(). \
                GetVariantSets().AddVariantSet("switchLOD")
            lod_variants.SetVariantSelection(model_lod)

        # Set default prim
        root_prim = stage.GetPrimAtPath('/ROOT')
        stage.SetDefaultPrim(root_prim)

        # print(stage.GetRootLayer().ExportToString())
        stage.GetRootLayer().Export(self.output_path)

    def __update_db(self, variant_data):
        from reveries.common.publish import (
            publish_subset, publish_version, publish_representation
        )

        # Update lod data
        for high_mod_name, _high_data in variant_data.items():
            for _lod_sub_name, _lod_data in _high_data.get('lod_subsets').items():
                _info = '{}:{}'.format(high_mod_name, _lod_data['lod_type'])

                _filter = {
                    'name': _lod_sub_name, 'type': 'subset',
                    'parent': self.asset['_id']
                }
                _update = {'data.lod.info': _info}

                io.update_many(_filter, update={'$set': _update})

            # high data
            _info = '{}:high'.format(high_mod_name)
            _filter = {
                'name': high_mod_name, 'type': 'subset',
                'parent': self.asset['_id']
            }
            _update = {'data.lod.info': _info}

            io.update_many(_filter, update={'$set': _update})

        # === Publish subset === #
        subset_name = 'renderPrim'
        families = ['reveries.usd.pre_prim']
        subset_id = publish_subset.publish(
            self.asset['_id'], subset_name, families,
            subsetGroup='USD'
        )

        # === Publish version === #
        project = io.find_one({'type': 'project'})
        task = 'global'
        if project['name'] in ['202112_AttackOnTitan']:
            task = 'modeling'
        version_id = publish_version.publish(
            subset_id, task=task,
            default_model_variant=self.default_mod_variant,
            dependencies=self.dependencies
        )
        version = io.find_one({'_id': version_id})

        # === Publish representation === #
        name = 'USD'
        reps_data = {
            'entryFileName': os.path.basename(self.output_path),
        }
        reps_id = publish_representation.publish(
            version_id, name, [self.output_path], delete_source=False, data=reps_data)
        if reps_id:
            print('subset name: {}\nsubset id: {}\npublish done.\n'.format(
                subset_name, subset_id))

        # Add version assetInfo
        self._add_ver_assetInfo(subset_id, version)

    def _add_ver_assetInfo(self, subset_id, version):
        usd_file = self.pub_getter.get_files(
            subset_id, key='entryFileName').get('USD', '')
        if not usd_file:
            return

        asset_info = get_asset_info_data(
            self.asset,
            version='v{:03d}'.format(version['name'])
        )
        if not asset_info:
            return

        stage = usd_utils.open_stage(usd_file)
        root_prim = stage.GetPrimAtPath('/ROOT')
        root_layer = stage.GetRootLayer()

        # Add assetInfo
        root_prim.SetAssetInfo(asset_info)
        root_layer.customLayerData = asset_info

        # print(stage.GetRootLayer().ExportToString())
        stage.GetRootLayer().Export(usd_file)


def prim_export(
        asset_name, output_path, prim_type='render', publish=False,
        default_mod_variant=None
):
    _dir = os.path.dirname(output_path)
    if not os.path.exists(_dir):
        os.makedirs(_dir)
        os.chmod(_dir, 777)

    # Export process
    exporter = AssetPrePrimUSDExport(
        asset_name, output_path,
        default_mod_variant=default_mod_variant,
        prim_type=prim_type, publish=publish
    )
    exporter.export()
