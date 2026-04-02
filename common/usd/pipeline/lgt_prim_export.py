import os

from avalon import io
from reveries.common import get_fps


class LgtPrimExport(object):
    def __init__(self, shot_name, output_path, publish=False):
        self.output_path = output_path
        self.shot_name = shot_name
        self.shot = io.find_one({'name': self.shot_name, 'type': 'asset'})

        self._export()
        if publish:
            self._do_publish()

    def _get_lgt_layer_usd(self):
        from reveries.common.usd import utils

        all_files = utils.get_lgt_prim_usd(self.shot_name)

        return all_files

    def _export(self):
        from pxr import Usd, UsdGeom, Kind

        lgt_usd_files = self._get_lgt_layer_usd()

        # Generate usd file
        stage = Usd.Stage.CreateInMemory()
        root_layer = stage.GetRootLayer()

        for _file in lgt_usd_files:
            root_layer.subLayerPaths.append(_file)

        UsdGeom.Xform.Define(stage, "/ROOT")
        root_prim = stage.GetPrimAtPath('/ROOT')

        stage.SetDefaultPrim(root_prim)
        stage.SetFramesPerSecond(get_fps())
        stage.SetTimeCodesPerSecond(get_fps())
        Usd.ModelAPI(root_prim).SetKind(Kind.Tokens.group)

        stage.GetRootLayer().Export(self.output_path)
        # print(stage.GetRootLayer().ExportToString())

    def _do_publish(self):
        from reveries.common.publish import publish_subset, \
            publish_version, \
            publish_representation, publish_latest

        # === Publish subset === #
        subset_name = 'lgtPrim'
        families = ['reveries.lgtPrim.usd']
        subset_id = publish_subset.publish(
            self.shot['_id'], subset_name, families,
            subsetGroup='Lighting',
        )

        # === Publish version === #
        version_id = publish_version.publish(
            subset_id, task='global'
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
    def export(cls, output_path, shot_name, publish=True):
        cls(output_path, shot_name, publish=publish)
