"""Check the package as shipped, without a network or a running Desktop instance."""
import base64
import json
from pathlib import Path
import runpy
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / 'desktop' / 'plugin.js'
NODE = shutil.which('node')


def test_package():
    bundle = BUNDLE.read_text(encoding='utf-8')
    build = runpy.run_path(str(ROOT / 'build.py'))
    assert bundle == build['assemble']()
    assert "id: 'icarus-flight'" in bundle
    assert 'name: icarus-flight' in (ROOT / 'plugin.yaml').read_text(encoding='utf-8').splitlines()
    assert len(bundle.encode()) < 16 * 1024 * 1024
    art = json.loads(bundle.rsplit(build['SEPARATOR'], 1)[1].rstrip()[:-1])
    assert len(art) == 408
    assert all(f'flare{i:02d}' in art for i in range(38))
    for key, value in art.items():
        image = base64.b64decode(value.split(',', 1)[1], validate=True)
        assert image[:4] == b'RIFF' and image[8:12] == b'WEBP', key
        assert int.from_bytes(image[4:8], 'little') + 8 == len(image), key


@pytest.mark.skipif(not NODE, reason='Node.js not installed')
def test_module_syntax():
    assert NODE is not None
    subprocess.run([NODE, '--input-type=module', '--check'], input=BUNDLE.read_bytes(), check=True, timeout=30)


@pytest.mark.skipif(not NODE, reason='Node.js not installed')
@pytest.mark.parametrize('script', sorted((ROOT / 'qa').glob('*.cjs')), ids=lambda p: p.stem)
def test_animation_and_physics(script):
    assert NODE is not None
    subprocess.run([NODE, str(script)], cwd=ROOT, check=True, timeout=60)
