import os
import uuid

from avalon import io
from pxr import Sdf, Usd, UsdGeom, UsdShade

FILE_NAME = 'assign.usd'


def _checkActive(path):
    import maya.cmds as cmds

    maya_path = path.replace('/', '|')
    if cmds.objExists(maya_path):
        if cmds.attributeQuery('intermediateObject', node=maya_path, ex=True):
            if cmds.getAttr('{}.intermediateObject'.format(maya_path)):
                return False

        return cmds.getAttr('{}.v'.format(maya_path))
    else:
        return True


def _get_mesh_lights_in_maya():
    import maya.cmds as cmds

    mesh_lights = []
    all_obj = cmds.listRelatives('|ROOT', allDescendents=True, fullPath=True)
    mesh_light_shape = cmds.ls(all_obj, long=True, type="aiMeshLight") or []

    for _obj in mesh_light_shape:
        _parent = cmds.listRelatives(_obj, parent=True, fullPath=True)
        _mesh = cmds.listRelatives(_parent, parent=True)
        mesh_lights.append(_mesh[0])

    return tuple(mesh_lights)


def export(
        output_node, merge=True, out_dir='', stripNS=True, **kwargs):
    import mtoa
    import maya.cmds as cmds

    if not output_node or not out_dir:
        return

    del_src = kwargs.get('del_src', False)

    out_path = r'{}/{}'.format(out_dir, FILE_NAME)
    src_path = os.path.join(out_dir, 'assign_src.usd')
    cmds.select(output_node)

    # Export source usd
    mtoa.core.createOptions()
    cmds.setAttr("defaultArnoldRenderOptions.exportDagName", 1)
    cmds.arnoldExportAss(
        output_node, f=src_path, s=1, shadowLinks=0,
        mask=24, lightLinks=0, forceTranslateShadingEngines=1,
        boundingBox=0, fullPath=1, exportAllShadingGroups=1, expandProcedurals=0
    )
    cmds.setAttr("defaultArnoldRenderOptions.exportDagName", 0)

    # Reset usd
    src_stage = Usd.Stage.Open(src_path)
    override_stage = Usd.Stage.CreateInMemory()
    materialPurpose = UsdShade.Tokens.allPurpose

    # Delete unused primitive
    skip_prims = [
        'Material', 'Scope', 'NurbsCurves', 'Shader',
        # 'GeomSubset',
    ]

    delete_prims = []
    maya_mesh_light = _get_mesh_lights_in_maya()
    for prim in src_stage.TraverseAll():
        if not str(prim.GetPath()).startswith('/ROOT'):
            delete_prims.append(prim.GetPath())
        elif str(prim.GetPath()).endswith(maya_mesh_light):
            delete_prims.append(prim.GetPath())

    if delete_prims:
        for _prim in delete_prims:
            src_stage.RemovePrim(_prim)

    # Recreate
    _over_prim_off_active = []
    for prim in src_stage.TraverseAll():
        prim_path = str(prim.GetPath())

        if prim.GetTypeName() in skip_prims:
            continue

        if prim.GetTypeName() in ['GeomSubset']:
            _over_prim = UsdGeom.Subset.Define(override_stage, prim_path)
            _over_prim.CreateElementTypeAttr('face')
            _over_prim.CreateFamilyNameAttr('materialBind')
            if prim.HasAttribute('indices'):
                _c_index = prim.GetAttribute('indices')
                if _c_index.HasValue():
                    value = list(_c_index.Get())
                    _over_prim.CreateIndicesAttr(value)
            _over_prim = _over_prim.GetPrim()
        else:
            _over_prim = override_stage.OverridePrim(prim_path)
            _over_prim.SetActive(True)

        material_value = prim.GetRelationship("material:binding")
        if material_value:
            value_obj = material_value.GetTargets()
            value = r'/ROOT/Looks{}'.format(value_obj[0].pathString)

            usdMaterial = UsdShade.Material.Define(
                src_stage, value
            )
            UsdShade.MaterialBindingAPI(_over_prim).Bind(
                usdMaterial, materialPurpose=materialPurpose)
            UsdShade.MaterialBindingAPI.Apply(_over_prim)

    root_prim = override_stage.GetPrimAtPath('/ROOT')
    override_stage.SetDefaultPrim(root_prim)

    # Fix primitive type
    _prim_path = "/ROOT"
    prim = override_stage.GetPrimAtPath(_prim_path)
    if prim:
        UsdGeom.Xform.Define(override_stage, _prim_path)

    # Remove look primitive
    _prim_path = "/ROOT/Looks"
    _prim = override_stage.GetPrimAtPath(_prim_path)
    if _prim:
        override_stage.RemovePrim(_prim_path)

    override_stage.Export(out_path)

    if del_src:
        src_stage = None
        os.remove(src_path)
