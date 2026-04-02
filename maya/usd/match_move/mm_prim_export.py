
import os

from avalon import io
from pxr import Usd, Sdf, UsdGeom

from reveries.common.usd import utils
from reveries.common import get_fps


class MatchMovePrimUSDBuilder(object):
    def __init__(self, shot_name='', out_path='', publish=False):
        self.shot_name = shot_name
        self.out_path = out_path
        self.publish = publish

        self.shot = io.find_one({'type': 'asset', 'name': shot_name})

    def export(self):
        self.stage = Usd.Stage.CreateInMemory()
        UsdGeom.Xform.Define(self.stage, "/ROOT")

        self.stage.GetRootLayer().documentation = \
            "MatchMove usd for {}".format(self.shot_name)

        _env_prim_path = '/ROOT/Environment'
        self.__create_prim(_env_prim_path)
        env_prim = self.stage.GetPrimAtPath(_env_prim_path)

        all_layer_usd = utils.get_matchmove_layer_usd(
            self.shot_name, latest=True)
        for _path in all_layer_usd:
            env_prim.GetReferences().AddReference(
                assetPath=_path, primPath='/ROOT'
            )

        root_prim = self.stage.GetPrimAtPath("/ROOT")
        self.stage.SetDefaultPrim(root_prim)

        self.stage.SetFramesPerSecond(get_fps())
        self.stage.SetTimeCodesPerSecond(get_fps())

        self.stage.GetRootLayer().Export(self.out_path)
        # print(self.stage.GetRootLayer().ExportToString())

        if self.publish:
            self._do_publish()

    def __create_prim(self, prim_path):
        _num = 2
        split_num = prim_path.count('/') + _num
        for _ in prim_path.split('/'):
            if split_num == _num:
                break
            _m = '/'.join(prim_path.split('/')[:_num])
            _num += 1
            UsdGeom.Xform.Define(self.stage, _m)

    def _do_publish(self):
        from reveries.common.publish import publish_subset, \
            publish_version, \
            publish_representation, publish_latest

        # === Publish subset === #
        subset_name = 'matchMovePrim'
        families = ['reveries.mmPrim.usd']
        subset_id = publish_subset.publish(
            self.shot['_id'], subset_name, families,
            subsetGroup='MatchMove'
        )

        # === Publish version === #
        version_id = publish_version.publish(
            subset_id, task='global'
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
                subset_name, subset_id))

        # === Publish latest === #
        publish_latest.publish(subset_id)
