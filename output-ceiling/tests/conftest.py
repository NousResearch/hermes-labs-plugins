"""Every test gets its own HERMES_HOME with the plugin installed there and enabled, loaded through
Hermes' real plugin discovery, so the middleware runs in core's real chains."""

from __future__ import annotations

import importlib
import json
import shutil
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def plugin(tmp_path, monkeypatch, request):
    """``request.param``: the plugin settings (a mapping). Returns the loaded ``guard`` module."""
    home = tmp_path / "hermes-home"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.delenv("HERMES_DELEGATED_CHILD_CONTEXT", raising=False)
    shutil.copytree(
        PLUGIN_ROOT,
        home / "plugins" / "output-ceiling",
        ignore=shutil.ignore_patterns("tests", "__pycache__", ".pytest_cache"),
    )
    param = getattr(request, "param", {})
    # ``{"__raw__": <anything>}`` writes that value as the settings entry as-is (malformed shapes).
    # ``{"__entry__": {...}}`` writes the whole ``plugins.entries.output-ceiling`` entry.
    if "__entry__" in param:
        entry = param["__entry__"]
    else:
        entry = {"settings": param["__raw__"] if "__raw__" in param else dict(param)}
    config = {"plugins": {"enabled": ["output-ceiling"], "entries": {"output-ceiling": entry}}}
    (home / "config.yaml").write_text(json.dumps(config), encoding="utf-8")  # JSON is valid YAML
    from hermes_cli.plugins import discover_plugins, get_plugin_manager

    discover_plugins(force=True)
    manager = get_plugin_manager()
    assert "output-ceiling" in manager._plugins
    package = manager._plugins["output-ceiling"].module
    yield importlib.import_module(f"{package.__name__}.guard")
    discover_plugins(force=True)  # the next test's home starts from its own config
