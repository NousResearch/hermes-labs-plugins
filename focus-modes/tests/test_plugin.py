"""Check the Focus Modes desktop package without a network or running Desktop."""
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / 'desktop' / 'plugin.js'
NODE = shutil.which('node')


def test_manifest_matches_bundle():
    manifest = (ROOT / 'plugin.yaml').read_text(encoding='utf-8')
    bundle = BUNDLE.read_text(encoding='utf-8')
    assert 'name: focus-modes' in manifest.splitlines()
    assert "const ID = 'focus-modes'" in bundle
    assert len(bundle.encode('utf-8')) < 16 * 1024 * 1024


@pytest.mark.skipif(not NODE, reason='Node.js not installed')
def test_module_syntax():
    subprocess.run([NODE, '--check', str(BUNDLE)], check=True, timeout=30)


@pytest.mark.skipif(not NODE, reason='Node.js not installed')
def test_headless_suite():
    subprocess.run(
        [NODE, str(ROOT / 'tests' / 'harness.mjs'), str(BUNDLE), str(ROOT / 'tests' / 'plugin.test.mjs')],
        cwd=ROOT,
        check=True,
        timeout=60,
    )
