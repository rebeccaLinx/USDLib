def load_maya_plugin():
    """
    Load usd plugin in current session
    """
    import maya.cmds as cmds

    PLUGIN_NAMES = ["pxrUsd", "pxrUsdPreviewSurface"]
    for plugin_name in PLUGIN_NAMES:
        try:
            cmds.loadPlugin(plugin_name, quiet=True)
        except Exception as e:
            pass


def get_export_hierarchy(geom, export_type="cache"):
    """
    Get export node long path and usd root path.
    :param geom: (str) Geometry name
    :param export_type: (str) cache/skeletons
    :return: Export node name and usd root path.
        export_node = "|..|..|HanMaleA_rig_02:HanMaleA_model_01_:Geometry"
        root_usd_path = "/rigDefault/ROOT/Group/Geometry/modelDefault/ROOT"
    """
    import maya.cmds as cmds

    cmds.listRelatives(geom, allDescendents=True)
    geom_long = cmds.ls(geom, long=True)
    if not geom_long:
        return '', ''
    parents = geom_long[0].split("|")[1:-1]
    parents_long_named = ["|".join(parents[:i])
                          for i in range(1, 1 + len(parents))]
    if export_type == "skeletons":
        export_node = [_p for _p in parents_long_named
                       if _p.endswith(':ROOT')]
    else:
        export_node = [_p for _p in parents_long_named
                       if _p.endswith(':Geometry')]  # MOD

    # Get mod root path
    root_usd_path = ''
    parents_without_ns = [parents[i].split(':')[-1]
                          for i in range(0, len(parents))]
    for item in ["|".join(parents_without_ns[:i])
                 for i in range(1, 1 + len(parents_without_ns))]:
        if "|" in item:
            if export_type == "skeletons":
                if item.endswith('ROOT'):
                    root_usd_path = '|{}'.format(item).replace('|', '/')
                    break
            else:
                if item.endswith('ROOT') and len(item.split('|')) != 2:
                    root_usd_path = '|{}'.format(item).\
                        replace('|MOD', '').replace('|', '/')
                    # break

    return export_node[0] if export_node else '', root_usd_path


def get_extra_data(root_path):
    """
    Get variant group and lod group
    :return: (dict)
    {
        'lod': {
            '|ROOT|ManB|up_grp': {
                'children_path': [
                    '|ROOT|ManB|up_grp|zTest_boxUp_model_03_:modelDefault',
                    '|ROOT|ManB|up_grp|zTest_boxUp_model_03_:modelLow',
                ],
                'var_set_name': 'up'
            }
        },
        'variant': {
            '|ROOT|ManB|clothes_grp': {
                'children_path': [
                    '|ROOT|ManB|clothes_grp|tshit_grp',
                    '|ROOT|ManB|clothes_grp|coat_grp',
                    '|ROOT|ManB|clothes_grp|inside_grp',
                    '|ROOT|ManB|clothes_grp|openCoat_grp'
                ],
                'var_set_name': 'clothes'
            }
        }
    }
    """
    import maya.cmds as cmds

    from avalon import io
    from reveries.maya import lib, pipeline
    from reveries.common import get_publish_files

    maya_var_data = {}
    maya_lod_data = {}

    children = cmds.listRelatives(
        root_path, allDescendents=True, type="transform", fullPath=True
    )

    # === Get variant group === #
    variant_key = 'USD_variantName'
    for child in children:
        if cmds.attributeQuery(variant_key, node=child, ex=True):
            maya_var_data.setdefault(child, dict()).update({
                'children_path': cmds.listRelatives(child, type="transform", fullPath=True) or [],
                'var_set_name': cmds.getAttr('{}.{}'.format(child, variant_key))
            })
            if cmds.referenceQuery(child, isNodeReferenced=True):
                maya_var_data[child].update({
                    'is_reference': True,
                })

    # === Get lod group === #
    lod_key = 'USD_switchLOD'
    for child in children:
        if cmds.attributeQuery(lod_key, node=child, ex=True):
            c_path = cmds.listRelatives(child, type="transform", fullPath=True)
            maya_lod_data.setdefault(child, dict()).update({
                'children_path': c_path,
                'var_set_name': cmds.getAttr('{}.{}'.format(child, lod_key))
            })
            if cmds.referenceQuery(child, isNodeReferenced=True):
                maya_lod_data[child].update({
                    'is_reference': True,
                })

    return {'variant': maya_var_data, 'lod': maya_lod_data}
