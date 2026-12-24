"""Embed the fonts in src/plugin.js and write desktop/plugin.js."""
import base64
import json
from pathlib import Path

root = Path(__file__).resolve().parent
styles = [
    ("SlopSans", "100 599", "normal"),
    ("SlopSans-Bold", "600 900", "normal"),
    ("SlopSans-Italic", "100 599", "italic"),
    ("SlopSans-BoldItalic", "600 900", "italic"),
]
fonts = [
    {"weight": weight, "style": style,
     "data": base64.b64encode((root / "fonts" / f"{name}.woff2").read_bytes()).decode()}
    for name, weight, style in styles
]
source = (root / "src/plugin.js").read_text(encoding="utf-8")
assert source.count("__FONTS__") == 1
(root / "desktop").mkdir(exist_ok=True)
(root / "desktop/plugin.js").write_text(source.replace("__FONTS__", json.dumps(fonts)), encoding="utf-8")
