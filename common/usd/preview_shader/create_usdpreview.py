import os

from pxr import Usd, UsdGeom, UsdShade, Sdf

from reveries.common.usd.preview_shader import ARNOLD_SHADER, REDSHIFT_SHADER

PREVIEW_FILE_NAME = 'look_preview.usda'
PREVIEW_SHADER_PATH = '/ROOT/Looks/preview_shaders'


class PreviewBuilder(object):
    def __init__(self, src_look_file):
        self.shader_dict = {}
        self.src_look_file = src_look_file
        self.save_path = os.path.join(
            os.path.dirname(src_look_file), PREVIEW_FILE_NAME)

        self._export()

    def _export(self):
        self.src_stage = Usd.Stage.Open(self.src_look_file)
        # src_layer = self.src_stage.GetRootLayer()

        # Get renderer
        look_prim = self.src_stage.GetPrimAtPath('/ROOT/Looks')
        renderer = look_prim.GetAssetInfoByKey('renderer')
        print('renderer: ', renderer)
        if renderer == 'arnold':
            self.shader_dict = ARNOLD_SHADER
        elif renderer == 'redshift':
            self.shader_dict = REDSHIFT_SHADER
        else:
            raise RuntimeError('Missing renderer data in file.')

        self.new_stage = Usd.Stage.CreateInMemory()
        # self.new_stage.OverridePrim('/ROOT/Looks')

        self.preview_scope = UsdGeom.Scope.Define(
            self.new_stage, PREVIEW_SHADER_PATH)

        # Create stRender
        self.reader = UsdShade.Shader.Define(
            self.new_stage, '{}/stReader'.format(PREVIEW_SHADER_PATH))
        self.reader.CreateIdAttr("UsdPrimvarReader_float2")
        self.reader.CreateInput("varname", Sdf.ValueTypeNames.Token).Set('st')

        for prim in self.src_stage.Traverse():
            # if 'Mask_SG' not in prim_path:
            #     continue

            if prim.GetTypeName() == 'Material':
                prim_path = str(prim.GetPath())

                self.new_stage.OverridePrim(prim_path)
                new_material = self.new_stage.GetPrimAtPath(prim_path)
                new_material_prim = UsdShade.Material(new_material)

                # attr_name = "outputs:arnold:surface"
                attr_obj = prim.GetAttribute(self.shader_dict['material_surface_output_attr'])
                attr_conect = attr_obj.GetConnections()

                # Get source shader primitive
                _shader_prim_path = str(attr_conect[0]).split('.')[0]
                _shader_prim = self.src_stage.GetPrimAtPath(_shader_prim_path)
                src_shader_prim = self.__get_material_shader(_shader_prim)
                print('src_shader_prim: ', src_shader_prim)
                if not src_shader_prim:
                    continue
                if not src_shader_prim.GetAttribute('info:id').Get():
                    continue

                src_texture_prim = self.__get_texture_shader(src_shader_prim)
                print('texture_prim: ', src_texture_prim)
                if src_texture_prim:
                    self.__create_texture_prim(src_texture_prim, src_shader_prim, new_material_prim)
                else:
                    self.__create_surface_prim(new_material_prim, src_shader_prim)

                # break

        # Default setting
        root_prim = self.new_stage.GetPrimAtPath('/ROOT')
        self.new_stage.SetDefaultPrim(root_prim)

        # Export usd
        # print(self.new_stage.GetRootLayer().ExportToString())
        self.new_stage.GetRootLayer().Export(self.save_path)

    def __create_surface_prim(self, new_material_prim, src_shader_prim, new_texture_prim=None):

        # Create preview shader
        shader = UsdShade.Shader.Define(
            self.new_stage,
            '{}/{}_MAT'.format(PREVIEW_SHADER_PATH, new_material_prim.GetPrim().GetName()))
        shader.CreateIdAttr('UsdPreviewSurface')

        if new_texture_prim:
            shader.CreateInput(
                'diffuseColor', Sdf.ValueTypeNames.Color3f).\
                ConnectToSource(new_texture_prim, 'rgb')
        else:
            # Get color value
            value = src_shader_prim.GetAttribute(self.shader_dict['material_color_attr']).Get()

            shader.CreateInput(
                "diffuseColor", Sdf.ValueTypeNames.Color3f).Set(value)

        new_material_prim.CreateSurfaceOutput().ConnectToSource(shader, 'surface')

    def __create_texture_prim(self, src_texture_prim, src_shader_prim, new_material_prim):
        attr_getter = src_texture_prim.GetAttribute(self.shader_dict['texture_file_attr']).Get()
        if isinstance(attr_getter, str):
            tex_path = attr_getter.replace('udim', 'UDIM')
        else:
            tex_path = attr_getter.path.replace('udim', 'UDIM')

        # Create texture shader
        new_texture_prim = UsdShade.Shader.Define(
            self.new_stage, '{}/{}_TEXTURE'.format(PREVIEW_SHADER_PATH, src_texture_prim.GetName())
        )
        new_texture_prim.CreateIdAttr('UsdUVTexture')
        new_texture_prim.CreateInput('file', Sdf.ValueTypeNames.Asset).Set(tex_path)

        new_texture_prim.CreateInput(
            'st',
            Sdf.ValueTypeNames.Float2).ConnectToSource(self.reader, 'result')
        new_texture_prim.CreateOutput('rgb', Sdf.ValueTypeNames.Float3)

        # Create preview shader
        self.__create_surface_prim(new_material_prim, src_shader_prim, new_texture_prim=new_texture_prim)

        # shader = UsdShade.Shader.Define(self.new_stage,
        #                                 '{}/{}_MAT'.format(PREVIEW_SHADER_PATH, src_texture_prim.GetName()))
        # shader.CreateIdAttr("UsdPreviewSurface")
        #
        # shader.CreateInput("diffuseColor",
        #                    Sdf.ValueTypeNames.Color3f).ConnectToSource(
        #     new_texture_prim, "rgb"
        # )
        #
        # new_material_prim.CreateSurfaceOutput().ConnectToSource(shader,
        #                                                         "surface")

    def __get_material_shader(self, prim):
        info_id = prim.GetAttribute('info:id').Get()

        if info_id == self.shader_dict['material_shader']:
            return prim

        _shaders = self.shader_dict['shaders']
        if info_id in _shaders.keys():
            _attr_name = _shaders[info_id]
            attr_connect = prim.GetAttribute(_attr_name).GetConnections()
            if not attr_connect:
                return None

            attr_connect = attr_connect[0]
            next_prim_path = str(attr_connect).split('.')[0]
            next_prim_prim = self.src_stage.GetPrimAtPath(next_prim_path)
            return self.__get_material_shader(next_prim_prim)

        # attr_obj = prim.GetAttribute(self.shader_dict['material_surface_output_attr'])
        # attr_conect = attr_obj.GetConnections()
        #
        # # Get source shader primitive
        # _shader_prim_path = str(attr_conect[0]).split('.')[0]

    def __get_texture_shader(self, prim):
        info_id = prim.GetAttribute('info:id').Get()

        if info_id == self.shader_dict['texture_shader']:
            return prim

        _shaders = self.shader_dict['shaders']
        if info_id in _shaders.keys():
            _attr_name = _shaders[info_id]
            attr_connect = prim.GetAttribute(_attr_name).GetConnections()
            if not attr_connect:
                return None

            attr_connect = attr_connect[0]
            next_prim_path = str(attr_connect).split('.')[0]
            next_prim_prim = self.src_stage.GetPrimAtPath(next_prim_path)
            return self.__get_texture_shader(next_prim_prim)

        return None


def export():
    src_look_file = r'Q:\199909_AvalonPlay\Avalon\CharBV5\GamerA\work\lookdev\houdini\scenes\preview_test\v002\look.usda'
    src_look_file = r'Q:\199909_AvalonPlay\Avalon\CharBV5\Prisoner\publish\lookDefault\v001\USD\look.usda'
    src_look_file = r'Q:\199909_AvalonPlay\Avalon\Char\MonsterSharkB\publish\lookDefault\v010\USD\look.usda'

    # BoxA
    # src_look_file = r'Q:\199909_AvalonPlay\Avalon\CharBV5\Box_A\work\lookdev\maya\scenes\test_preview\v002\look.usda'

    # BoxB
    # src_look_file = r'Q:\199909_AvalonPlay\Avalon\CharBV5\GamerA\work\lookdev\houdini\scenes\preview_test\boxB_v001\look.usda'

    builder = PreviewBuilder(src_look_file)

    print('Done...')
