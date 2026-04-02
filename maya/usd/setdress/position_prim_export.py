
import os

from pxr import Usd, Sdf, UsdGeom

from reveries.common import get_fps


def export(out_path='', p_data=None):
    """
    Export position prim usd file
    :param out_path: (str) out put file path
    :param p_data: (dict) position data. eg:
        {
            'Princess_Byzantine_geo_GP': {
                'asset': './geom.usd',
                'data': './position_data.usda'.
                'position_subset': {
                    'name': 'modelBrokenH',
                    'id': '654b53c2be193941ccf3cf3d'
                }
            }
        }
    :return: None
    """
    root_prim_name, _ = os.path.splitext(os.path.basename(out_path))
    stage = Usd.Stage.CreateInMemory()

    # _root_prim_path = r'/{}'.format(root_prim_name)
    _root_prim_path = r'/ROOT/Environment'
    _root_define = UsdGeom.Xform.Define(stage, _root_prim_path)
    _root_prim = stage.GetPrimAtPath(_root_prim_path)

    for _name, _data in p_data.items():
        _prim_path = r'{}/{}'.format(_root_prim_path, _name)
        _define = UsdGeom.Xform.Define(stage, _prim_path)
        _prim = stage.GetPrimAtPath(_prim_path)

        _prim.GetReferences().SetReferences([
            Sdf.Reference(_data['data']), Sdf.Reference(_data['asset'])
        ])

        mv = _prim.GetVariantSet("modelVariant")
        mv.SetVariantSelection(_data['position_subset']['name'])

    # Set default prim
    UsdGeom.Xform.Define(stage, "/ROOT")
    root_prim = stage.GetPrimAtPath('/ROOT')
    stage.SetDefaultPrim(root_prim)
    stage.SetFramesPerSecond(get_fps())
    stage.SetTimeCodesPerSecond(get_fps())

    # print(stage.GetRootLayer().ExportToString())
    stage.GetRootLayer().Export(out_path)
