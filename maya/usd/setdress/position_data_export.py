
import os
import re
from pxr import Sdf, Usd, UsdGeom, UsdShade

from reveries.common import get_fps


def export(export_grp, out_path, frame_range=[]):
    """

    :param export_grp: (str) export node name (stm has namespace)
    :param out_path:
    :param frame_range:
    :return:
    """
    import maya.cmds as cmds
    from reveries.maya import lib
    from reveries.maya.usd import load_maya_plugin
    from reveries.maya.usd.maya_export import MayaUsdExporter

    export_grp = cmds.ls(export_grp, long=True)[0]

    load_maya_plugin()
    out_dir = os.path.dirname(out_path)
    if not os.path.isdir(out_dir):
        os.makedirs(out_dir)

    # Export src file
    src_path = r'{}/src_tmp.usd'.format(out_dir)
    cmds.select(export_grp)
    exporter = MayaUsdExporter(
        node=export_grp,
        export_path=src_path, frame_range=frame_range, export_selected=True
    )
    exporter.mergeTransformAndShape = True
    exporter.animation = True
    exporter.export(force=True)
    cmds.select(cl=True)

    stage = Usd.Stage.Open(src_path)
    layer = stage.GetRootLayer()

    destination_path = '/ROOT/MOD'
    del_prims = ['NurbsCurves']
    del_attrs = [
        'doubleSided', 'extent', 'faceVertexCounts', 'faceVertexIndices',
        'normals', 'points', 'subdivisionScheme'
    ]

    # Get export prim path
    _export_prim = None
    # ns = '{}:'.format(lib.get_ns(export_grp).replace(':', ''))
    # export_prim_path = export_grp.replace(ns, '').replace('|', '/')

    components = export_grp.lstrip('|').split('|')
    export_prim_path = '/' + '/'.join(
        re.sub(r'.*?:', '', comp) for comp in components)

    for prim in stage.TraverseAll():
        if export_prim_path in str(prim.GetPath()):
            _export_prim = prim
            break

    root_usd_path, _ = export_prim_path.rsplit('/', 1)  # '/modelDefault/ROOT'
    top_root = root_usd_path.split('/')[1]

    # test
    # export_prim_path = export_prim_path.replace('/', '')
    # top_root = export_prim_path
    # root_usd_path = r'/{}/ROOT'.format(top_root)
    # test end

    temp_layer = Sdf.Layer.CreateAnonymous()
    Sdf.CopySpec(layer, root_usd_path, temp_layer, '/temp')
    stage.RemovePrim(root_usd_path)
    UsdGeom.Xform.Define(stage, destination_path)
    Sdf.CopySpec(temp_layer, '/temp', layer, destination_path)
    temp_layer.Clear()

    delete_prims = []
    for prim in stage.TraverseAll():
        if prim.GetTypeName() in del_prims:
            delete_prims.append(prim.GetPath())

        if prim.GetTypeName() in ['Mesh']:
            for attr in del_attrs:
                prim.RemoveProperty(attr)

    stage.RemovePrim('/{}'.format(top_root))
    if delete_prims:
        for _prim in delete_prims:
            stage.RemovePrim(_prim)

    root_prim = stage.GetPrimAtPath('/ROOT')
    stage.SetDefaultPrim(root_prim)

    # stage.SetFramesPerSecond(get_fps())
    # stage.SetTimeCodesPerSecond(get_fps())

    # print(stage.GetRootLayer().ExportToString())
    stage.Export(out_path)
