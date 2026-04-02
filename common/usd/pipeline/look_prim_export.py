import os

from pxr import Usd, Sdf, UsdGeom

from avalon import io, api
from reveries.common.usd import utils as usd_utils


def _get_renderer():
    project = io.find_one({'type': 'project'})
    return project.get('renderer')


def _get_pub_dir(subset, version_name=None):
    asset = io.find_one({'_id': subset['parent']})
    if version_name:
        version = io.find_one(
            {'type': 'version', 'parent': subset['_id'], 'name': version_name})
    else:
        version = io.find_one(
            {'type': 'version', 'parent': subset['_id']}, sort=[("name", -1)])
    _pub_root = api.get_publish_path('USD', version, subset, asset)
    return _pub_root, version


def export(
        output_path, create_mode='new', subset_id='',
        version_name=None, tmp_dir=None
):
    # Get avalon data
    subset = None
    version = None

    if subset_id:
        subset = io.find_one({'_id': io.ObjectId(subset_id)})
        _pub_root, version = _get_pub_dir(subset, version_name=version_name)
    else:
        _pub_root = tmp_dir

    output_dir = os.path.dirname(output_path)
    _split_files = []
    _paths = []
    for file in os.listdir(_pub_root):
        if file.startswith('over_scale.'):
            _paths.append(Sdf.Reference(r'./{}'.format(file)))
        if file.startswith('over_scale_mesh_lgt.'):
            _paths.append(Sdf.Reference(r'./{}'.format(file)))

    for file in os.listdir(_pub_root):
        if file.startswith('assign.'):
            # _split_files.append(file)
            _paths.append(Sdf.Reference(r'./{}'.format(file)))
        elif file.startswith('look.'):
            # _split_files.append(file)
            _paths.append(Sdf.Reference(r'./{}'.format(file)))
        elif file.startswith('mesh_light.'):
            # _split_files.append(file)
            _paths.append(Sdf.Reference(r'./{}'.format(file)))

    # Create usd file
    stage = Usd.Stage.CreateInMemory()
    UsdGeom.Xform.Define(stage, "/ROOT")
    root_prim = stage.GetPrimAtPath("/ROOT")
    root_prim.GetReferences().SetReferences(_paths)

    stage.SetDefaultPrim(root_prim)

    if create_mode == 'new':
        pass

    if create_mode == 'edit' and subset_id:
        output_path = r'{}\{}.usda'.format(_pub_root, subset['name'])

    # print(stage.GetRootLayer().ExportToString())
    stage.GetRootLayer().Export(output_path)

    # Create preview
    if _get_renderer() in ['arnold']:
        from ms.usd.util.look import create_arnold_preview

        preview_creater = create_arnold_preview.create(
            output_path, output_dir=output_dir
        )
        preview_file_name = preview_creater.file_name
        if os.path.exists(f'{output_dir}/{preview_file_name}'):
            # Update merge
            src_stage = usd_utils.open_stage(output_path)
            root_prim = src_stage.GetPrimAtPath("/ROOT")
            root_prim.GetReferences().AddReference('./{}'.format(preview_file_name))
            src_stage.GetRootLayer().Export(output_path)

    if create_mode == 'edit' and os.path.exists(output_path):
        _update = {
            'data.entryFileName': '{}.usda'.format(subset['name']),
        }
        rps = io.find_one(
            {'parent': version['_id'], 'type': 'representation', 'name': 'USD'})
        if rps:
            io.update_many({'_id': rps['_id']}, update={'$set': _update})
            print('representation update: {}'.format(rps['_id']))
