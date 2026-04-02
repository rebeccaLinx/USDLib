import os

from pxr import Usd, UsdGeom, UsdShade


def _checkActive(path):
    import maya.cmds as cmds

    maya_path = path.replace('/', '|')
    if cmds.objExists(maya_path):
        # if maya_path.hasAttr('intermediateObject'):
        if cmds.attributeQuery('intermediateObject', node=maya_path, ex=True):
            # if maya_path.getAttr('intermediateObject'):
            if cmds.getAttr('{}.intermediateObject'.format(maya_path)):
                return False

        return cmds.getAttr('{}.v'.format(maya_path))
    else:
        return True


def export(
        output_node, merge=True, out_path='', stripNS=False):
    """
    Export mesh assignment for vray
    :param output_node:
    :param merge:
    :param out_path:
    :param stripNS: Set to False, ignore from args
    :return:
    """
    import maya.cmds as cmds
    from reveries.maya.usd.maya_export import MayaUsdExporter

    def _add_material():
        material_value = prim.GetRelationship("material:binding")
        if material_value:
            value_obj = material_value.GetTargets()
            value = value_obj[0].pathString

            usdMaterial = UsdShade.Material.Define(stage, value)
            UsdShade.MaterialBindingAPI(_over_prim).Bind(
                usdMaterial, materialPurpose=materialPurpose)

    if not output_node or not out_path:
        return

    _dir = os.path.dirname(out_path)
    _tmp_path = os.path.join(_dir, 'assign_tmp.usd')
    cmds.select(output_node)

    exporter = MayaUsdExporter(export_path=_tmp_path, node=output_node)
    exporter.exportUVs = False
    exporter.mergeTransformAndShape = merge  # self.shape_merge
    exporter.animation = False
    exporter.stripNamespaces = False
    exporter.shadingMode = 'vray'
    exporter.export()

    skip_prims = [
        'Material', 'GeomSubset', 'Scope', 'NurbsCurves', 'Shader'
    ]
    stage = Usd.Stage.Open(_tmp_path)

    override_stage = Usd.Stage.CreateInMemory()
    materialPurpose = UsdShade.Tokens.allPurpose

    for prim in stage.TraverseAll():
        prim_path = str(prim.GetPath())

        if prim.GetTypeName() in skip_prims:
            continue

        stage.OverridePrim(prim_path)

        _over_prim = override_stage.OverridePrim(prim_path)
        _over_prim.SetActive(_checkActive(str(prim.GetPath())))

        _children = prim.GetChildren()

        if _children:
            for _child_prim in _children:

                if _child_prim.GetTypeName() not in ['GeomSubset']:
                    _add_material()
                    continue

                material_value = _child_prim.GetRelationship("material:binding")
                if material_value:
                    _c_prim_path = '{}/{}'.format(prim_path,
                                                  _child_prim.GetName())
                    _c_prim = UsdGeom.Subset.Define(override_stage,
                                                    _c_prim_path)

                    value_obj = material_value.GetTargets()
                    value = value_obj[0].pathString

                    usdMaterial = UsdShade.Material.Define(stage, value)
                    UsdShade.MaterialBindingAPI(_c_prim).Bind(
                        usdMaterial, materialPurpose=materialPurpose)

                    _c_prim.CreateElementTypeAttr('face')
                    _c_prim.CreateFamilyNameAttr('materialBind')
                    if _child_prim.HasAttribute('indices'):
                        _c_index = _child_prim.GetAttribute('indices')
                        if _c_index.HasValue():
                            value = list(_c_index.Get())
                            _c_prim.CreateIndicesAttr(value)
        else:
            _add_material()
            # # add material binding
            # material_value = prim.GetRelationship("material:binding")
            # if material_value:
            #     value_obj = material_value.GetTargets()
            #     value = value_obj[0].pathString
            #
            #     usdMaterial = UsdShade.Material.Define(stage, value)
            #     UsdShade.MaterialBindingAPI(_over_prim).Bind(
            #         usdMaterial, materialPurpose=materialPurpose)

    root_prim = override_stage.GetPrimAtPath('/ROOT')
    override_stage.SetDefaultPrim(root_prim)

    # print(override_stage.GetRootLayer().ExportToString())
    override_stage.Export(out_path)

    return True
