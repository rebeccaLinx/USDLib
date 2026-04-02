
import os

mtoa_ver = os.environ.get('REZ_ARNOLD_MTOA_VERSION')

if mtoa_ver.startswith('5.3'):
    from .v5_3 import looks_export
else:
    from .v5_4 import looks_export

__all__ = [
    'looks_export'
]
