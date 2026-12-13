"""Reassemble the reviewable JS modules, retaining the embedded WebP artwork."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BUNDLE = ROOT / 'desktop' / 'plugin.js'
MODULES = ('plugin', 'companion', 'takeoff', 'run', 'meridian', 'sound', 'landing', 'islands', 'overlay')
SEPARATOR = '\nconst ART='


def assemble():
    # The asset table is the only copy of the offline renders. Never overwrite a damaged table.
    _, found, table = BUNDLE.read_text(encoding='utf-8').rpartition(SEPARATOR)
    if not found or not table.rstrip().endswith(';'):
        raise ValueError('Missing artwork table')
    assets = json.loads(table.rstrip()[:-1])
    if not assets or not all(value.startswith('data:image/webp;base64,') for value in assets.values()):
        raise ValueError('Expected inline WebP images')
    code = '\n'.join((ROOT / 'src' / f'{name}.js').read_text(encoding='utf-8') for name in MODULES)
    return code + SEPARATOR + table


if __name__ == '__main__':
    BUNDLE.write_text(assemble(), encoding='utf-8', newline='\n')
