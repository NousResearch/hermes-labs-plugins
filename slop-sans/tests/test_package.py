"""desktop/plugin.js is generated; a stale copy ships old fonts or old code."""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_bundle_matches_source(tmp_path):
    for name in ("src", "fonts"):
        shutil.copytree(ROOT / name, tmp_path / name)
    shutil.copy(ROOT / "build.py", tmp_path)
    subprocess.run([sys.executable, str(tmp_path / "build.py")], check=True)
    built = (tmp_path / "desktop/plugin.js").read_text(encoding="utf-8")
    assert built == (ROOT / "desktop/plugin.js").read_text(encoding="utf-8")
