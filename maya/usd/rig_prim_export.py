import os
import json
import logging

from avalon import io

from ms.usd.util import get_asset_usd

from reveries.maya import utils
from reveries.maya import lib, pipeline
from reveries.maya.usd import skeldata_export, get_extra_data
from reveries.common import get_publish_files

RIGPRIM_FILE_NAME = 'rig_prim.usda'
RIGPRIM_ALL_FILE_NAME = 'rig_prim_all.usda'

log = logging.getLogger('RigPrimExporter')


class RigPrimValidation(object):
    def __init__(self):
        self.validation_result = True
        self.validation_log = []
        self.model_data = {}

        _extra_data = get_extra_data('|ROOT|Group|Geometry')
        self.var_data = _extra_data.get('variant', {})
        self.lod_data = _extra_data.get('lod', {})

    def get_invalid_group(self):
        _, invalid_group = utils.get_model_reference_group("Geometry")
        return invalid_group

    def _has_variant(self, maya_path):
        _has_variant = False

        for obj in list(self.var_data.keys()):
            if obj in maya_path or maya_path in obj:
                _has_variant = True
                break

        return _has_variant

    def _is_lod_model(self, maya_path):
        import maya.cmds as cmds

        _parent = cmds.listRelatives(maya_path, parent=True, fullPath=True)[0]
        if _parent in self.lod_data.keys():
            return True
        return False

    def get_model_subset_data(self, skip_var=False):
        """
        Get model data
        :param skip_var: skip variant set
        :return: model_data = {
            'zTest_boxUp_model_03_:modelDefault': {
                'asset_id': '66f0ea1417e0726f0cd8b9e7',
                'usd_prim_path': '|ROOT|Group|Geometry|up_grp|modelDefault|ROOT',
                'maya_long_path': '|ROOT|Group|Geometry|up_grp|zTest_boxUp_model_03_:modelDefault|zTest_boxUp_model_03_:ROOT',
                'subset_id': '66f1055117e0728ad80db978',
                'version_id': '66f10fe917e072740885d1f2',
                'asset_prim_file': r'O:/202310_96/Avalon/Assets/Prop/zTest_boxUp/global/publish/assetPrim/v001/USD/asset_prim.usda'
            },
            'zTest_boxUp_model_04_:modelLow': {
                'asset_id': '66f0ea1417e0726f0cd8b9e7',
                'usd_prim_path': '|ROOT|Group|Geometry|up_grp|modelLow|ROOT',
                'maya_long_path': '|ROOT|Group|Geometry|up_grp|zTest_boxUp_model_04_:modelLow|zTest_boxUp_model_04_:ROOT',
                'subset_id': '66f1124317e072740885d200',
                'version_id': '66f1124417e072740885d205',
                'asset_prim_file': r'O:/202310_96/Avalon/Assets/Prop/zTest_boxUp/global/publish/assetPrim/v001/USD/asset_prim.usda'
            },
        }
        """
        import maya.cmds as cmds

        model_group, _ = utils.get_model_reference_group("Geometry")

        for _group in model_group:
            children = cmds.listRelatives(
                _group, allDescendents=True, type="transform")

            for _child in reversed(children):
                if not _child.endswith("ROOT"):
                    continue

                maya_long_path = cmds.ls(_child, long=True)[0]
                if not skip_var and self._has_variant(maya_long_path):
                    continue

                ns = _child.split(":")[0]
                container = pipeline.get_container_from_namespace(ns)
                # maya_long_path = cmds.ls(_child, long=True)[0]
                prim_path = maya_long_path.replace("{}:".format(ns), '')

                subset_id = cmds.getAttr("{}.subsetId".format(container))
                asset_id = cmds.getAttr("{}.assetId".format(container))
                version_id = cmds.getAttr("{}.versionId".format(container))

                _grp_short_name = cmds.ls(_group, long=False)[0]
                self.model_data.setdefault(
                    _grp_short_name, dict())["asset_id"] = \
                    self._check_id_exists(asset_id, _grp_short_name, "Asset")
                self.model_data[_grp_short_name]["subset_id"] = \
                    self._check_id_exists(subset_id, _grp_short_name, "Subset")
                self.model_data[_grp_short_name]["version_id"] = \
                    self._check_id_exists(version_id, _grp_short_name, "Version")

                self.model_data[_grp_short_name]["maya_long_path"] = maya_long_path
                self.model_data[_grp_short_name]["usd_prim_path"] = prim_path
                self.model_data[_grp_short_name]["asset_prim_file"] = \
                    self._get_asset_prim_file(_grp_short_name, asset_id)

                self.model_data[_grp_short_name]['is_lod'] = self._is_lod_model(_group)

                # Add all geom data
                mod_subset = io.find_one({'_id': io.ObjectId(subset_id)})
                all_model_file = get_publish_files.get_files(
                    mod_subset['_id'], key="allGeomFileName").get("USD", "")
                if all_model_file:
                    self.model_data[_grp_short_name]["has_all_geom"] = True

                break

        return self.model_data

    def _check_id_exists(self, _id, grp_name, id_type):
        _filter = {
            "_id": io.ObjectId(_id)
        }
        _data = io.find_one(_filter)
        if _data:
            return _id
        else:
            self._set_log("{}: {} not exist in publish.".format(grp_name, id_type))
            return None

    def _get_asset_prim_file(self, grp_name, asset_id):
        asset_prim_file = get_asset_usd(asset_id=asset_id)

        if not asset_prim_file:
            self._set_log("{}: Missing asset_prim.usd file.".format(grp_name))

        return asset_prim_file

    def check_variant_grp(self):
        import maya.cmds as cmds

        children = cmds.listRelatives(
            '|ROOT|Group|Geometry',
            allDescendents=True, type="transform", fullPath=True
        )

        variant_grps = []
        for child_name in children:
            if cmds.attributeQuery('USD_variantName', node=child_name, ex=True):
                variant_grps.append(child_name.split(':')[-1])

        same_grp = set([x for x in variant_grps if variant_grps.count(x) > 1])
        if same_grp:
            self._set_log("Variant group has duplicates name.\n"
                          "variant_grps={}".format(variant_grps))

    def _set_log(self, msg):
        self.validation_result = False
        self.validation_log.append(msg)


class RigPrimExporter(object):
    def __init__(self, output_dir, data_exporter):
        """
        Export rig usd file.
        :param output_dir (str): Output path dir
        :param model_data (dict): Model data.
            Example:
            model_data={
                'MonsterSharkB_model_01_:modelDefault': {
                    'asset_id': u'5faa433292db633f34cbc8ab',
                    'asset_prim_file': u'/.../USD/asset_prim.usda',
                    'subset_id': u'5faa539092db6347b83feb78',
                    'usd_prim_path': u'|ROOT|Group|Geometry|modelDefault|ROOT',
                }
            }
        var_export_data = {
            'shape': {
                'torus': 'skel_var_torus.usd',
                'cube': 'skel_var_cube.usd',
                'ball': 'skel_var_ball.usd',
                'cone': 'skel_var_cone.usd'
            }
        }
        """
        self.validator = RigPrimValidation()

        self.model_data = self.validator.get_model_subset_data()
        self.output_path = os.path.join(output_dir, RIGPRIM_FILE_NAME)
        self.rig_all_path = os.path.join(output_dir, RIGPRIM_ALL_FILE_NAME)

        self.data_exporter = data_exporter
        self.var_export_data = data_exporter.var_files
        self.lod_export_data = data_exporter.lod_files

    def export(self):
        self._export(self.output_path)

        if self.var_export_data:
            # Export rig usd has all model in file without variant set
            self.model_data = self.validator.get_model_subset_data(skip_var=True)
            self._export(self.rig_all_path, without_var=True)

    def _export(self, output_path, without_var=False):
        from pxr import Usd, Sdf, UsdGeom, UsdSkel
        from reveries.common import get_fps
        from reveries.common.usd.utils import get_UpAxis

        stage = Usd.Stage.CreateInMemory()

        for _, _data in self.model_data.items():
            if _data.get('is_lod', False):
                continue

            usd_prim_path = _data["usd_prim_path"].replace("|", "/")
            UsdGeom.Xform.Define(stage, usd_prim_path)
            prim = stage.GetPrimAtPath(usd_prim_path)

            asset_prim_file = _data["asset_prim_file"]

            if asset_prim_file:
                prim.GetReferences().AddReference(
                    assetPath = asset_prim_file,
                    primPath = "/ROOT"
                )

            _subset = io.find_one({'_id': io.ObjectId(_data["subset_id"])})
            if _subset:
                mv = prim.GetVariantSet("modelVariant")
                mv.SetVariantSelection(_subset['name'])

                lod_var_set = prim.GetVariantSet("switchLOD")
                lod_info = _subset['data'].get('lod', {}).get('info')
                if lod_info:
                    mod_key = lod_info.split(':')[0]
                    mod_lod = lod_info.split(':')[1]
                    lod_var_set.SetVariantSelection(mod_lod)
                    mv.SetVariantSelection(mod_key)
                elif _subset['name'].lower().endswith('low'):
                    lod_var_set.SetVariantSelection('low')
                    mv.SetVariantSelection(_subset['name'].replace('Low', ''))

                if _data.get('has_all_geom') and without_var:
                    _all_key = 'all'
                    if lod_info:
                        mod_lod = lod_info.split(':')[1]
                        _all_key = 'all_{}'.format(mod_lod)
                    lod_var_set.SetVariantSelection(_all_key)

        # Add skeleton data usd
        _data_file = skeldata_export.SKELDATA_NAME
        if without_var:
            _data_file = skeldata_export.SKELDATA_ALL_NAME
        skele_usd = r'./{}'.format(_data_file)  # self._get_skeleton_usd_file()
        root_layer = stage.GetRootLayer()
        root_layer.subLayerPaths.append(skele_usd)

        # Add variant data
        UsdSkel.Root.Define(stage, '/ROOT/Group')
        grp_prim = stage.GetPrimAtPath('/ROOT/Group')
        if self.var_export_data and not without_var:
            self._add_mod_variant(grp_prim)

        # Add lod variant
        if self.lod_export_data:
            self._add_lod_variant(grp_prim)

        # Stage setting
        root_prim = stage.GetPrimAtPath('/ROOT')
        stage.SetDefaultPrim(root_prim)
        stage.SetFramesPerSecond(get_fps())
        stage.SetTimeCodesPerSecond(get_fps())
        UsdGeom.SetStageUpAxis(stage, get_UpAxis(host="Maya"))

        stage.GetRootLayer().Export(output_path)
        # print(stage.GetRootLayer().ExportToString())

    def _add_mod_variant(self, grp_prim):
        for var_set_name, _var_data in self.var_export_data.items():
            mv = grp_prim.GetVariantSet(var_set_name)
            with mv.GetVariantEditContext():
                for _key, _file_name in _var_data.items():
                    mv.AddVariant(_key)
                    mv.SetVariantSelection(_key)

                    with mv.GetVariantEditContext():
                        grp_prim.GetReferences().AddReference(
                            assetPath='./var_{}/{}'.format(
                                var_set_name, _file_name),
                            primPath="/ROOT/Group"
                        )
            # Reset default
            all_keys = [k.split('|')[-1] for k in _var_data.keys()]
            all_keys.sort()
            mv.SetVariantSelection(all_keys[0])

    def _add_lod_variant(self, grp_prim):
        for var_set_name, _var_data in self.lod_export_data.items():
            mv = grp_prim.GetVariantSet('LOD_{}'.format(var_set_name))
            with mv.GetVariantEditContext():
                for _key, _file_name in _var_data.items():
                    mv.AddVariant(_key)
                    mv.SetVariantSelection(_key)

                    with mv.GetVariantEditContext():
                        grp_prim.GetReferences().AddReference(
                            assetPath='./lod_{}/{}'.format(var_set_name,
                                                           _file_name),
                            primPath="/ROOT/Group"
                        )
            # Reset default
            all_keys = [k.split('|')[-1] for k in _var_data.keys()]
            all_keys.sort()
            mv.SetVariantSelection(all_keys[0])


def export(
        output_dir, model_subset_data=None
):
    if not os.path.isdir(output_dir):
        os.makedirs(output_dir)

    validator = RigPrimValidation()
    validator.check_variant_grp()

    if not validator.validation_result:
        for _log in validator.validation_log:
            log.error(_log)
        raise Exception("Rig usd validation failed.")

    # region === Export rig skeleton usd === #
    # Export source
    src_exporter = skeldata_export.RigPrimSourceExporter(
        out_dir=output_dir, shape_merge=True)

    # Export skeleton usd
    data_exporter = skeldata_export.SkelDataExtractor(
        source_path=src_exporter.source_path)
    log.info('Skeletons cache export done.')
    # endregion

    # region === Export model data === #
    if not model_subset_data:
        model_data = validator.get_model_subset_data()
        invalid_group = validator.get_invalid_group()
        model_subset_data = {
            "model_data": model_data,
            "invalid_group": invalid_group
        }
    json_path = os.path.join(output_dir, "model_subset_data.json")
    with open(json_path, 'w') as f:
        json.dump(model_subset_data, f, ensure_ascii=False, indent=4)
    log.info('Json data export done.')
    # endregion

    # region == Export rigPrim == #
    exporter = RigPrimExporter(output_dir, data_exporter)
    exporter.export()
    # endregion

    log.info('Rig USD Export Done')
    return exporter  # {'var_files': var_files}
