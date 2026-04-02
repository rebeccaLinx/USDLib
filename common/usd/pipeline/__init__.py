
import os
import time


def get_asset_info_data(entity, version=None, **kwargs):
    avalon_ver = os.getenv('AVALON_VERSION', '0').split('.')
    if int(avalon_ver[0]) < 3:
        return {}

    add_info = {
        'name': entity['name'],
        'id': str(entity['_id']),
        'silo': entity['silo'],
        'update_time': time.strftime("%Y%m%dT%H%M%SZ"),
        'avalon_major': int(avalon_ver[0]),
        'avalon_minor': int(avalon_ver[1]),
        'avalon_build': int(avalon_ver[2]),
    }
    if version:
        add_info['version'] = version  # v001

    return add_info
