import os
import time
import uuid

from avalon import io

from reveries.common import get_publish_files
from reveries.common.usd import utils as usd_utils
from reveries.common.usd.pipeline import get_asset_info_data

PRIM_FILE = 'asset_prim.usda'
CLASS_FILE = 'asset_class.usda'


class USDAssetPrimExport(object):
    def __init__(self, asset_name, output_dir=None, publish=False):
        self.asset_name = asset_name
        self.publish = publish

        _filter = {"type": "asset", "name": asset_name}
        self.asset = io.find_one(_filter)

        self.output_dir = output_dir or self._get_output_dir()
        self.output_prim_path = r'{}/{}'.format(self.output_dir, PRIM_FILE)
        self.output_class_path = r'{}/{}'.format(self.output_dir, CLASS_FILE)

        self.dependencies = {}
        self.pub_getter = get_publish_files.GetPublishData()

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

    def _get_model_prim_data(self):
        mod_prim_data = {}
        _filter = {
            'type': 'subset',
            'parent': self.asset['_id'],
            'data.families': 'reveries.usd.model_prim',
            'data.subsetGroup': {"$nin": ['Trash Bin', 'TDtest']},
        }
        for _subset in io.find(_filter):
            _version = io.find_one(
                {'type': 'version', 'parent': _subset['_id']}, sort=[("name", -1)])
            if not _version:
                continue

            if 'default_look_variant' not in list(_version['data'].keys()):
                continue

            mod_prim_data.setdefault(_subset['name'], dict()).update({
                'default_look': _version['data']['default_look_variant'],
                'id': str(_subset['_id'])
            })

        return mod_prim_data

    def _export_class(self):
        from pxr import Sdf, Usd, UsdGeom

        stage = Usd.Stage.CreateInMemory()

        # Create class primitiv
        class_p = r'/__CLASS__'
        UsdGeom.Xform.Define(stage, class_p)
        class_prim = stage.GetPrimAtPath(class_p)
        class_prim.SetMetadata("kind", 'group')

        # Create asset primitive
        asset_p = '{}/{}'.format(class_p, self.asset_name)
        UsdGeom.Xform.Define(stage, asset_p)
        asset_prim = stage.GetPrimAtPath(asset_p)
        asset_prim.SetMetadata("kind", 'component')

        # Add payload
        asset_prim.GetPayloads().AddPayload(Sdf.Payload(r'./{}'.format(PRIM_FILE)))

        print(stage.GetRootLayer().ExportToString())
        stage.GetRootLayer().Export(self.output_class_path)

    def _export_prim(self, has_proxy, usd_files):
        from pxr import Usd, UsdGeom

        stage = Usd.Stage.CreateInMemory()

        # Create ROOT define
        UsdGeom.Xform.Define(stage, "/ROOT")
        root_prim = stage.GetPrimAtPath('/ROOT')
        stage.SetDefaultPrim(root_prim)

        # Check proxy/render options
        if has_proxy:
            render_define = UsdGeom.Xform.Define(stage, r'/ROOT/modelDefault')
            proxy_define = UsdGeom.Xform.Define(stage, r'/ROOT/modelDefaultProxy')

            render_define.CreatePurposeAttr('render')
            proxy_define.CreatePurposeAttr('proxy')

        # Create sublayer
        root_layer = stage.GetRootLayer()

        for _, paths in usd_files.items():
            if paths:
                root_layer.subLayerPaths.append(paths[0])

        # print(stage.GetRootLayer().ExportToString())
        stage.GetRootLayer().Export(self.output_prim_path)

    def export(self):
        usd_files = {}
        has_proxy = False

        mod_def_var_key = ''
        mod_prim_data = self._get_model_prim_data()

        # Get usd file from subset
        for subset_name in ['renderPrim', 'proxyPrim']:
            _filter = {
                "type": "subset",
                "name": subset_name,
                "parent": self.asset['_id']
            }
            subset = io.find_one(_filter)
            if not subset:
                continue

            subset_id = subset['_id']
            usd_files[subset_name] = self.pub_getter.get_files(subset_id).get('USD', [])
            self.dependencies.setdefault(
                str(self.pub_getter.version['_id']), dict()).update(
                    {'count': 1}
                )

            if subset_name == 'proxyPrim':
                has_proxy = True

            # Check model/look variant default key
            version = io.find_one(
                {'type': 'version', 'parent': subset['_id']}, sort=[("name", -1)])
            if not version:
                continue
            if 'default_model_variant' in version['data']:
                mod_def_var_key = version['data']['default_model_variant']

        self._export_prim(has_proxy, usd_files)
        # self._export_class()

        if self.publish:
            self.__update_db(
                mod_def_var_key=mod_def_var_key,
                mod_prim_data=mod_prim_data
            )

    def __update_db(self, mod_def_var_key=None, mod_prim_data=None):
        from reveries.common.publish import publish_subset, \
            publish_version, \
            publish_representation, publish_latest

        # === Publish subset === #
        subset_name = 'assetPrim'
        families = ['reveries.usd.asset_prim']
        subset_id = publish_subset.publish(
            self.asset['_id'], subset_name, families,
            # subsetGroup='USD'
        )

        # === Publish version === #
        # v_name = 1
        # version_data = io.find_one(
        #     {'type': 'version', 'parent': subset_id}, sort=[("name", -1)])
        # if version_data:
        #     v_name = version_data["name"]
        v_name = None
        if os.getenv('AVALON_VERSION', '').startswith('2'):
            v_name = 1
            version_data = io.find_one(
                {'type': 'version', 'parent': subset_id}, sort=[("name", -1)])
            if version_data:
                v_name = version_data["name"]

        version_id = publish_version.publish(
            subset_id, task='global',
            default_model_variant=mod_def_var_key,
            mod_prim_data=mod_prim_data,
            version_name=v_name,
            dependencies=self.dependencies
        )
        version = io.find_one({'_id': version_id})

        # === Publish representation === #
        name = 'USD'
        reps_data = {
            'entryFileName': os.path.basename(self.output_prim_path)
        }
        pub_files = [self.output_prim_path]

        if os.path.exists(self.output_class_path):
            pub_files.append(self.output_class_path)
            reps_data.update({
                'classFileName': os.path.basename(self.output_class_path)
            })
        reps_id = publish_representation.publish(
            version_id, name, pub_files,
            delete_source=False, data=reps_data,
            force_update=True
        )
        if reps_id:
            print('subset name: {}\nsubset id: {}\npublish done.\n'.format(
                subset_name, subset_id))

        # Add version assetInfo
        self._add_ver_assetInfo(subset_id, version)

        # Fix old v001
        # self._fix_old_v001(subset_id)

        # === Publish latest === #
        publish_latest.publish(subset_id)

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

    def _fix_old_v001(self, subset_id):
        from pxr import Usd, UsdGeom

        file_path = get_publish_files.get_files(
            subset_id, version=1, key='entryFileName').get('USD', None)

        _dir = os.path.dirname(file_path)
        fix_file = r'{}/asset_prim_srcV001.usda'.format(_dir)
        if os.path.exists(fix_file):
            print('asset-v001 fix exists, skip.')
            return

        os.rename(file_path, fix_file)

        # Create new usd to latest.usd
        stage = Usd.Stage.CreateInMemory()

        # Create ROOT define
        UsdGeom.Xform.Define(stage, "/ROOT")
        root_prim = stage.GetPrimAtPath('/ROOT')
        stage.SetDefaultPrim(root_prim)
        root_layer = stage.GetRootLayer()
        root_layer.subLayerPaths.append(r'../../assetPrim_latest.usda')

        stage.GetRootLayer().Export(file_path)


def export(asset_name, output_dir=None, publish=False):
    exporter = USDAssetPrimExport(
        asset_name=asset_name,
        output_dir=output_dir,
        publish=publish
    )
    exporter.export()
