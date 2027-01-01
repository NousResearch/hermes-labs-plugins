"""Exercise the same stored settings in plugin discovery and the Desktop editor."""
import json
import shutil
from pathlib import Path

import pytest

from hermes_cli.plugins import PluginManager
from hermes_cli.plugins_settings import plugin_settings_fields, save_plugin_settings


NAME = "skill-review-guard"


@pytest.mark.parametrize("isolation", ["in_process", "host"])
def test_review_policy(tmp_path, monkeypatch, isolation):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    plugin = tmp_path / "plugins" / NAME
    plugin.mkdir(parents=True)
    for filename in ("plugin.yaml", "__init__.py"):
        shutil.copy(Path(__file__).parents[1] / filename, plugin)
    config = {"plugins": {"enabled": [NAME], "isolation": isolation, "entries": {
        NAME: {"settings": {"excluded_models": [" Tiny ", "org/small", ""]}},
    }}}
    (tmp_path / "config.yaml").write_text(json.dumps(config), encoding="utf-8")
    manager = PluginManager()
    manager.discover_and_load()

    def review(model):
        return manager.invoke_hook("pre_background_review", model=model, provider="router")

    skip = [{"action": "skip_skills"}]
    assert review("tiny") == review("vendor/TINY") == review("org/small") == skip
    assert not review("other/small")
    assert not review("tiny-plus")
    assert not review("")
    field, = plugin_settings_fields(NAME, plugin)
    assert field["type"] == "json"
    save_plugin_settings(NAME, plugin, {"excluded_models": ["new"]})
    assert review("new") == skip
    assert not review("tiny")
    save_plugin_settings(NAME, plugin, {"excluded_models": []})
    assert not review("new")
