ARNOLD_SHADER = {
    'shaders': {
        'arnold:standard_surface': 'inputs:base_color',
        'arnold:color_correct': 'inputs:input',
    },
    'texture_shader': 'arnold:image',
    'texture_file_attr': 'inputs:filename',

    'material_surface_output_attr': 'outputs:arnold:surface',
    'material_shader': 'arnold:standard_surface',
    'material_color_attr': 'inputs:base_color',
}

REDSHIFT_SHADER = {
    'texture_shader': 'redshift::TextureSampler',
    'texture_file_attr': 'inputs:tex0',

    'material_surface_output_attr': 'outputs:Redshift:surface',
    'material_shader': 'redshift::Material',
    'material_color_attr': 'inputs:diffuse_color',

    'shaders': {
            'redshift_usd_material': 'inputs:Surface',
            'redshift::Material': 'inputs:diffuse_color',
            'redshift::TextureSampler': 'inputs:tex0',
        },
}
