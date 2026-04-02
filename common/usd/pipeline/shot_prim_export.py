# -*- coding: utf-8 -*-
import os
import time
import uuid

from avalon import io

from pxr import Usd, UsdGeom, Kind
from reveries.common import get_frame_range
from reveries.common import timing, get_fps
from ms.usd import util as usd_utils
# from reveries.common.usd import utils


class ShotUsdBuilder(object):
    @timing
    def __init__(
            self,
            shot_name='', frame_range=[], output_dir=None, publish=False
    ):
        self.stage = None
        self.usd_dict = {}
        self.shot_data = {}
        self.shot_name = shot_name
        self.publish = publish
        self.output_dir = output_dir or self._get_output_dir()
        self.output_path = r'{}/{}.usda'.format(self.output_dir, self.shot_name)

        # Check frame range
        if frame_range:
            self.frame_in, self.frame_out = frame_range
        else:
            self.frame_in, self.frame_out = get_frame_range.get(self.shot_name)

        _filter = {"type": "asset", "name": self.shot_name}
        self.shot_data = io.find_one(_filter)

        self._get_shot_data()
        # self._build()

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

    def _get_shot_data(self):
        """
        Get shot data.
        usd_dict = {
            'lay': r'/.../publish/layPrim/v001/USD/lay_prim.usda',
            'ani': r'/.../publish/aniPrim/v012/USD/ani_prim.usda',
            'cam': r'/.../publish/camPrim/v001/USD/cam_prim.usda',
            'fx': r'/.../publish/aniPrim/v013/USD/fx_prim.usda',
        }
        """
        self.usd_dict = usd_utils.get_shot_usd_dependency_data(
            self.shot_name, latest=False
        )

        # from pprint import pprint
        # pprint(self.usd_dict)

    def _build(self):
        self.stage = Usd.Stage.CreateInMemory()
        self.stage.SetStartTimeCode(self.frame_in)
        self.stage.SetEndTimeCode(self.frame_out)

        # Create shot prim
        self.stage.GetRootLayer().documentation = \
            "Shot usd for {}".format(self.shot_name)
        root_layer = self.stage.GetRootLayer()

        for _step, _data in self.usd_dict.items():
            if _data.get('file_path'):
                _file_path = _data['file_path']
                root_layer.subLayerPaths.append(_file_path)

        # Set default prim to ROOT
        root_define = UsdGeom.Xform.Define(self.stage, "/ROOT")
        root_prim = self.stage.GetPrimAtPath("/ROOT")
        self.stage.SetDefaultPrim(root_prim)
        Usd.ModelAPI(root_prim).SetKind(Kind.Tokens.assembly)

        self.stage.SetFramesPerSecond(get_fps())
        self.stage.SetTimeCodesPerSecond(get_fps())

        _layer_data = self._get_custom_data()
        if _layer_data:
            root_layer = self.stage.GetRootLayer()
            root_layer.customLayerData = _layer_data

    def _get_custom_data(self):
        _layer_data = {}

        for _step, _data in self.usd_dict.items():
            _layer_data[_step] = str(_data['ver_id'])
        return _layer_data

    def _build_bk_reference_model(self):
        self.stage = Usd.Stage.CreateInMemory()
        self.stage.SetStartTimeCode(self.frame_in)
        self.stage.SetEndTimeCode(self.frame_out)

        # Create shot prim
        root_define = UsdGeom.Xform.Define(self.stage, "/ROOT")
        root_prim = self.stage.GetPrimAtPath("/ROOT")
        self.stage.GetRootLayer().documentation = \
            "Shot usd for {}".format(self.shot_name)

        # Add shot variants
        step_variants = root_define.GetPrim().GetVariantSets().\
            AddVariantSet("step")

        with step_variants.GetVariantEditContext():
            # Set ani option
            self._set_step_variants("ani", step_variants, root_prim)

            # Set lay option
            self._set_step_variants("lay", step_variants, root_prim)

            # Set lay option
            self._set_step_variants("fx", step_variants, root_prim)

            # Set final option
            self._set_step_variants("final", step_variants, root_prim)

        # Add camera sublayer
        if "cam" in self.usd_dict.keys():
            root_layer = self.stage.GetRootLayer()
            root_layer.subLayerPaths.append(self.usd_dict["cam"])

        # Add matchmove
        self._add_matchmove_usd()

        # Add lighting
        self._add_lighting_usd()

        # Set default prim to ROOT
        root_prim = self.stage.GetPrimAtPath("/ROOT")
        self.stage.SetDefaultPrim(root_prim)

    def _add_matchmove_usd(self):
        _file = usd_utils.get_matchmove_prim_usd(self.shot_name)
        if _file:
            root_layer = self.stage.GetRootLayer()
            root_layer.subLayerPaths.append(_file)

    def _add_lighting_usd(self):
        all_files = usd_utils.get_lgt_prim_usd(self.shot_name)
        root_layer = self.stage.GetRootLayer()
        for _file_path in all_files:
            root_layer.subLayerPaths.append(_file_path)

    def _set_step_variants(self, step_name, step_variants, root_prim):
        """
        Generate step variant option
        :param step_name: (str) Step name, ani/lay/fx/final
        :param step_variants: (obj)
        :param root_prim: (obj)
        :return:
        """
        # Set final option
        # print("Running step: {}".format(step_name))
        step_variants.AddVariant(step_name)
        step_variants.SetVariantSelection(step_name)

        step_usd_key = ["fx", "ani", "lay"]
        usd_dict_key = list(self.usd_dict.keys())

        if step_name == "final":
            with step_variants.GetVariantEditContext():
                for step in step_usd_key:
                    if step in usd_dict_key:
                        root_prim.GetReferences().AddReference(
                            assetPath=self.usd_dict[step],
                            primPath="/ROOT"
                        )
        elif step_name in usd_dict_key:
            with step_variants.GetVariantEditContext():
                root_prim.GetReferences().AddReference(
                    assetPath=self.usd_dict[step_name],
                    primPath="/ROOT"
                )

    def export(self, save_path=None):
        self._build()
        self.stage.GetRootLayer().Export(self.output_path)
        # print(self.stage.GetRootLayer().ExportToString())

        if self.publish:
            self._do_publish()

    def _get_dependencies_data(self):
        dep_data = {}
        for _, _data in self.usd_dict.items():
            dep_data[str(_data['ver_id'])] = {'count': 1}
        return dep_data

    def _do_publish(self):
        from reveries.common.publish import publish_subset, \
            publish_version, \
            publish_representation, publish_latest

        # === Publish subset === #
        subset_name = 'shotPrim'
        families = ['reveries.shot.usd']
        subset_id = publish_subset.publish(
            self.shot_data['_id'], subset_name, families,
        )

        # === Publish version === #
        version_id = publish_version.publish(
            subset_id, task='global',
            dependencies=self._get_dependencies_data()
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


def build(shot_name, output_dir=None, publish=True):
    builder = ShotUsdBuilder(
        shot_name=shot_name, output_dir=output_dir, publish=publish
    )
    builder.export()
