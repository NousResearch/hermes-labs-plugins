"""Every test gets its own HERMES_HOME with the plugin installed there and enabled, loaded through
Hermes' real plugin discovery, so the middleware and hooks run in core's real chains."""

from __future__ import annotations

import importlib
import json
import shutil
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[1]


# 1 call = 1000 output tokens at $100/M = $0.10 (the prompts in these tests are a few tokens).
PRICES = {"test-model": {"input": 0.0, "output": 100.0}}


@pytest.fixture
def plugin(tmp_path, monkeypatch, request):
    """``request.param``: the plugin settings on top of ``PRICES``. Returns the loaded module."""
    home = tmp_path / "hermes-home"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.delenv("HERMES_DELEGATED_CHILD_CONTEXT", raising=False)
    shutil.copytree(PLUGIN_ROOT, home / "plugins" / "spend-reserve",
                    ignore=shutil.ignore_patterns("tests", "__pycache__", ".pytest_cache"))
    param = getattr(request, "param", {})
    # ``{"__raw__": <anything>}`` writes that value as the settings entry as-is (malformed shapes).
    # ``{"__entry__": {...}}`` writes the whole ``plugins.entries.spend-reserve`` entry (settings and/or
    # the legacy ``config`` subtree, or neither).
    if "__entry__" in param:
        entry = param["__entry__"]
    else:
        entry = {"settings": param["__raw__"] if "__raw__" in param else {"prices": PRICES, **param}}
    config = {"plugins": {"enabled": ["spend-reserve"], "entries": {"spend-reserve": entry}}}
    (home / "config.yaml").write_text(json.dumps(config), encoding="utf-8")  # JSON is valid YAML
    from hermes_cli.plugins import discover_plugins, get_plugin_manager

    discover_plugins(force=True)
    manager = get_plugin_manager()
    assert "spend-reserve" in manager._plugins
    package = manager._plugins["spend-reserve"].module
    yield importlib.import_module(f"{package.__name__}.reserve")
    discover_plugins(force=True)  # the next test's home starts from its own config
