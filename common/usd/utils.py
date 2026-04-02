import os

from avalon import io

from ms.usd.util import *


# def get_UpAxis(host=""):
#     assert host, "Please provide host name."
#
#     from pxr import UsdGeom
#
#     if host.lower() in ["maya", "houdini"]:
#         return UsdGeom.Tokens.y


# def get_asset_usd(asset_name=None, asset_id=None, reps_key='entryFileName'):
#     from reveries.common import get_publish_files
#
#     if asset_name:
#         asset = io.find_one({
#             'type': 'asset',
#             'name': asset_name
#         })
#         asset_id = asset['_id']
#     elif asset_id:
#         asset_id = io.ObjectId(asset_id)
#     else:
#         raise AttributeError('Please give asset name or asset id')
#
#     _filter = {"type": "subset", "name": "assetPrim", "parent": asset_id}
#     assetPrim = io.find_one(_filter)
#     if not assetPrim:
#         return None
#
#     publish_files = get_publish_files.get_files(assetPrim['_id'], key=reps_key)
#     file_path = publish_files.get('USD')
#
#     return file_path


# TODO: delete below later
# def get_asset_prim_usd(asset_name=None, asset_id=None, reps_key='entryFileName'):
#     from reveries.common import get_publish_files
#
#     if asset_name:
#         asset = io.find_one({
#             'type': 'asset',
#             'name': asset_name
#         })
#         asset_id = asset['_id']
#     elif asset_id:
#         asset_id = io.ObjectId(asset_id)
#     else:
#         raise AttributeError('Please give asset name or asset id')
#
#     _filter = {"type": "subset", "name": "assetPrim", "parent": asset_id}
#     assetprim_data = io.find_one(_filter)
#     if not assetprim_data:
#         return None
#
#     publish_files = get_publish_files.get_files(
#         assetprim_data['_id'],  key=reps_key)
#     prim_path = publish_files.get('USD')
#
#     # prim_path = None
#     # if asset_prim_usd_files:
#     #     sorted_by_mtime = sorted(
#     #         asset_prim_usd_files, key=lambda t: -os.stat(t).st_mtime)
#     #     prim_path = sorted_by_mtime[0]
#
#     return prim_path
#
#
# def get_lgt_prim_usd(shot_name):
#     from reveries.common import get_publish_files
#     shot = io.find_one({'type': 'asset', 'name': shot_name})
#     if not shot:
#         print('No shot found: {}'.format(shot_name))
#         return []
#
#     _filter = {
#         'type': 'subset',
#         'parent': shot['_id'],
#         'data.families': 'reveries.lgt.usd',
#         'data.subsetGroup': {'$nin': ['Trash Bin', 'TDtest']}
#     }
#     _lgt_subsets = io.find(_filter)
#     if not _lgt_subsets:
#         print('No lgt usd files found.')
#         return []
#
#     all_files = []
#     for _subset in _lgt_subsets:
#         _files = get_publish_files.get_files(_subset['_id']).get('USD', None)
#         if _files:
#             all_files.append(_files[0])
#     return all_files
#
#
# def get_matchmove_layer_usd(shot_name, latest=False):
#     from reveries.common import get_publish_files
#
#     key = 'entryFileName'
#     if latest:
#         key = 'latestFileName'
#
#     shot = io.find_one({'type': 'asset', 'name': shot_name})
#     if not shot:
#         print('No shot found: {}'.format(shot_name))
#         return []
#
#     _filter = {
#         'type': 'subset',
#         'parent': shot['_id'],
#         'data.families': {'$in': [
#             'reveries.matchMoveLayer.usd'
#         ]},
#         'data.subsetGroup': {'$nin': ['Trash Bin', 'TDtest']}
#     }
#     _subsets = io.find(_filter)
#     if not _subsets:
#         print('No matchmove usd files found.')
#         return []
#
#     all_files = []
#     for _subset in _subsets:
#         _file = get_publish_files.get_files(_subset['_id'], key=key).get('USD', None)
#         if not _file:
#             _file = get_publish_files.get_files(_subset['_id'], key='entryFileName').get('USD', None)
#         if _file:
#             all_files.append(_file)
#     return all_files
#
#
# def get_matchmove_prim_usd(shot_name):
#     from reveries.common import get_publish_files
#
#     shot = io.find_one({'type': 'asset', 'name': shot_name})
#     if not shot:
#         print('No shot found: {}'.format(shot_name))
#         return None
#
#     _filter = {
#         'type': 'subset',
#         'parent': shot['_id'],
#         'data.families': 'reveries.mmPrim.usd',
#         'data.subsetGroup': {'$nin': ['Trash Bin', 'TDtest']}
#     }
#     _subsets = io.find(_filter)
#     if not _subsets:
#         print('No matchMovePrim usd file found.')
#         return None
#
#     for _subset in _subsets:
#         _files = get_publish_files.get_files(_subset['_id']).get('USD', None)
#         if _files:
#             sorted_by_mtime = sorted(_files, key=lambda t: -os.stat(t).st_mtime)
#             return sorted_by_mtime[0]
#     return None
#
#
# def get_shot_usd_dependency_data(shot_name, latest=True):
#     from reveries.common import get_publish_files
#
#     usd_dict = {}
#
#     # Get shot id
#     _filter = {"type": "asset", "name": shot_name}
#     shot_data = io.find_one(_filter)
#     file_getter = get_publish_files.GetPublishData()
#
#     # Get camPrim/aniPrim/layPrim usd file
#     # for step_key in ['ani', 'cam', 'lay', 'fx', 'lgt', 'mm']:
#     for _data in [
#         ('ani', 'reveries.ani.usd'), ('cam', 'reveries.camera.usd'),
#         ('lay', 'reveries.layout.usd'), ('fx', 'reveries.fx.usd'),
#         ('lgt', 'reveries.lgtPrim.usd'), ('mm', 'reveries.mmPrim.usd'),
#         ('crowd', 'reveries.crowdPrim.usd')
#     ]:
#         _filter = {
#             "type": "subset",
#             "parent": shot_data['_id'],
#             # "name": "{}Prim".format(step_key)
#             "data.families": _data[1],
#             'data.subsetGroup': {"$nin": ['Trash Bin', 'TDtest']},
#         }
#         prim_data = io.find_one(_filter)
#         if prim_data:
#             if latest:
#                 latest_file = get_publish_files.get_files(
#                     prim_data["_id"],
#                     key="latestFileName").get("USD", "")
#                 usd_dict[_data[0]] = {'file_path': latest_file}
#             else:
#                 ver_file = file_getter.get_files(
#                     subset_id=prim_data["_id"], key="entryFileName"
#                 ).get("USD", "")
#
#                 usd_dict[_data[0]] = {
#                     'file_path': ver_file,
#                     'ver_id': file_getter.version['_id']
#                 }
#     return usd_dict


# def open_stage(file_path, add_mask=None):
#     from pxr import Usd, Sdf
#
#     layer = Sdf.Layer.FindOrOpen(file_path)
#     default_prim_name = layer.defaultPrim
#
#     mask = Usd.StagePopulationMask()
#     mask.Add('/{}'.format(default_prim_name))
#     if add_mask:
#         mask.Add('/{}'.format(add_mask))
#
#     stage = Usd.Stage.OpenMasked(file_path, mask)
#
#     return stage


# def get_step_families():
#     return [
#         'reveries.camera.usd',
#         'reveries.ani.usd',
#         'reveries.layout.usd',
#         'reveries.mmPrim.usd',
#         'reveries.cfxPrim.usd',
#         'reveries.crowdPrim.usd',
#         'reveries.fx.usd',
#         'reveries.lgtPrim.usd',
#         'reveries.shot.usd'
#     ]
