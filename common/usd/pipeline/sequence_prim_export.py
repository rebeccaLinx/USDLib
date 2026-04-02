# -*- coding: utf-8 -*-
import os
from avalon import io

from pxr import Usd, UsdGeom
from reveries.common import timing, get_fps


class SequenceUsdBuilder(object):
    @timing
    def __init__(self, sh0000=None, shot_name=None):

        self.sh0000 = None
        if sh0000:
            self.sh0000 = sh0000
        elif shot_name:
            self.sh0000 = io.find_one({
                'name': shot_name, 'type': 'asset'})
        if not self.sh0000:
            raise RuntimeError('No sh0000 given.')

        self.stage = None
        self.usd_dict = {}

        self._get_sequence_data()
        self._build()

    def _get_sequence_data(self):
        from reveries.common import get_publish_files

        self.usd_dict = {}

        _filter = {
            "type": "asset",
            "data.visualParent": self.sh0000["data"]["sequence_id"]
        }

        for shot in io.find(_filter):
            if shot['_id'] == self.sh0000['_id']:
                continue
            _filter = {
                "type": "subset",
                "parent": shot['_id'],
                "name": "shotPrim"
            }
            prim_data = io.find_one(_filter)
            if prim_data:
                latest_file = get_publish_files.get_files(
                    prim_data["_id"],
                    key="latestFileName").get("USD", "")
                if not latest_file:
                    latest_file = get_publish_files.get_files(
                        prim_data["_id"],
                        key="entryFileName").get("USD", "")
                self.usd_dict[shot["name"]] = latest_file

        # from pprint import pprint
        # pprint(self.usd_dict)

    def _build(self):
        self.stage = Usd.Stage.CreateInMemory()
        # self.stage.SetStartTimeCode(self.frame_in)
        # self.stage.SetEndTimeCode(self.frame_out)

        # Create shot prim
        root_define = UsdGeom.Xform.Define(self.stage, "/ROOT")
        root_prim = self.stage.GetPrimAtPath("/ROOT")
        self.stage.GetRootLayer().documentation = \
            "Sequence usd for {}".format(self.sh0000["sequence"])

        # Add shot variants
        shot_variants = root_define.GetPrim().GetVariantSets().\
            AddVariantSet("shot")

        with shot_variants.GetVariantEditContext():
            for shot in self.usd_dict:
                self._set_shot_variants(shot, shot_variants, root_prim)

        # Set default prim to ROOT
        root_prim = self.stage.GetPrimAtPath("/ROOT")
        self.stage.SetDefaultPrim(root_prim)

        self.stage.SetFramesPerSecond(get_fps())
        self.stage.SetTimeCodesPerSecond(get_fps())

        print("Done")

    @timing
    def _set_shot_variants(self, shot_name, shot_variants, root_prim):
        _key = shot_name.replace('+', '_')
        shot_variants.AddVariant(_key)
        shot_variants.SetVariantSelection(_key)

        with shot_variants.GetVariantEditContext():
            root_prim.GetReferences().AddReference(
                assetPath=self.usd_dict[shot_name],
                primPath="/ROOT"
            )

    def export(self, save_path, publish=False):
        self.stage.GetRootLayer().Export(save_path)

        if publish:
            self._do_publish(save_path)

    def _do_publish(self, output_path):
        from reveries.common.publish import publish_subset, \
            publish_version, \
            publish_representation, publish_latest

        # === Publish subset === #
        subset_name = 'seqPrim'
        families = ['reveries.sequence.usd']
        subset_id = publish_subset.publish(
            self.sh0000['_id'], subset_name, families,
        )

        # === Publish version === #
        version_id = publish_version.publish(subset_id, task='global')

        # === Publish representation === #
        name = 'USD'
        reps_data = {
            'entryFileName': os.path.basename(output_path),
        }
        reps_id = publish_representation.publish(
            version_id, name, [output_path], delete_source=False,
            data=reps_data)
        if reps_id:
            print('subset name: {}\nsubset id: {}\npublish done.\n'.format(
                subset_name, subset_id))

        # === Publish latest === #
        publish_latest.publish(subset_id)

        return True
