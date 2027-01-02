"""Standalone-plugin contracts: the registry entry, the env bridge, the manifest, and the inert guard on cores
that still bundle IRC."""

import importlib
import logging
import types
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]


class _Ctx:
    def __init__(self):
        self.kwargs = None
        self.hooks = []

    def register_platform(self, **kwargs):
        self.kwargs = kwargs

    def register_hook(self, name, callback):
        self.hooks.append(name)


def _register_mod():
    return importlib.import_module("irc_plugin.register")


def _fake_core(monkeypatch, root):
    register_mod = _register_mod()
    (root / "plugins" / "platforms").mkdir(parents=True, exist_ok=True)
    packages = {"plugins.platforms": types.SimpleNamespace(__path__=[str(root / "plugins" / "platforms")])}
    monkeypatch.setattr(register_mod.importlib, "import_module", packages.__getitem__)
    return register_mod


def _manifest_names(section):
    """``- name: X`` / ``- X`` items of one top-level list in plugin.yaml."""
    lines = (_ROOT / "plugin.yaml").read_text(encoding="utf-8").splitlines()
    names = []
    for line in lines[lines.index(f"{section}:") + 1:]:
        if line and not line.startswith(" "):
            break
        if line.startswith("  - "):
            names.append(line[4:].removeprefix("name: ").strip())
    return names


def test_registers_the_irc_platform(monkeypatch):
    register_mod = _register_mod()
    monkeypatch.setattr(register_mod, "core_ships_irc", lambda: False)
    ctx = _Ctx()
    register_mod.register(ctx)
    kw = ctx.kwargs
    assert kw["name"] == "irc" and kw["label"] == "IRC"
    assert kw["allowed_users_env"] == "IRC_ALLOWED_USERS" and kw["allow_all_env"] == "IRC_ALLOW_ALL_USERS"
    assert kw["cron_deliver_env_var"] == "IRC_HOME_CHANNEL"


@pytest.mark.plugin_registry
def test_registry_serves_the_plugin_adapter():
    from gateway.platform_registry import platform_registry

    assert platform_registry.get("irc").adapter_factory is importlib.import_module("irc_plugin.adapter").IRCAdapter


@pytest.mark.plugin_registry
def test_gateway_config_enables_irc_from_env(monkeypatch):
    """The real config loader turns the profile's env into an enabled ``platforms.irc``."""
    from gateway.config import Platform, load_gateway_config

    monkeypatch.setenv("IRC_SERVER", "irc.example")
    monkeypatch.setenv("IRC_CHANNEL", "#hermes")
    pconf = load_gateway_config().platforms.get(Platform("irc"))
    assert pconf is not None and pconf.enabled
    assert (pconf.extra["server"], pconf.extra["channel"]) == ("irc.example", "#hermes")
    assert pconf.home_channel is not None and pconf.home_channel.chat_id == "#hermes"


@pytest.mark.plugin_registry
def test_progress_lines_are_off_by_default_and_a_users_setting_wins():
    """Every progress line would stay in the channel: IRC cannot edit or remove one."""
    from gateway.display_config import resolve_display_setting

    assert resolve_display_setting({}, "irc", "tool_progress") == "off"
    assert resolve_display_setting({}, "irc", "interim_assistant_messages") is False
    chosen = {"display": {"platforms": {"irc": {"tool_progress": "all"}}}}
    assert resolve_display_setting(chosen, "irc", "tool_progress") == "all"


@pytest.mark.plugin_registry
def test_a_setup_in_config_yaml_alone_gets_an_adapter_and_no_setup_gets_none(tmp_path):
    from gateway.config import Platform, load_gateway_config
    from gateway.platform_registry import platform_registry

    irc = Platform("irc")
    assert irc not in load_gateway_config().platforms  # nothing to install must not mean "on"
    (tmp_path / ".hermes-home" / "config.yaml").write_text(
        "platforms:\n  irc:\n    enabled: true\n    extra: {server: irc.example, channel: '#hermes'}\n", encoding="utf-8")
    adapter = platform_registry.create_adapter("irc", load_gateway_config().platforms[irc])
    assert adapter is not None and (adapter.server, adapter.channel) == ("irc.example", "#hermes")


def test_manifest_matches_what_register_uses():
    lines = (_ROOT / "plugin.yaml").read_text(encoding="utf-8").splitlines()
    assert "name: irc" in lines and "kind: platform" in lines
    assert set(_manifest_names("requires_env")) == set(_register_mod().platform_kwargs()["required_env"])
    assert {"IRC_CA_BUNDLE", "IRC_ALLOW_INVALID_SSL"} <= set(_manifest_names("optional_env"))


def test_manifest_tls_optional_env_metadata():
    import hermes_yaml

    data = hermes_yaml.safe_load((_ROOT / "plugin.yaml").read_text(encoding="utf-8"))
    by_name = {entry["name"]: entry for entry in data["optional_env"] if isinstance(entry, dict)}
    for name in ("IRC_CA_BUNDLE", "IRC_ALLOW_INVALID_SSL"):
        assert by_name[name]["description"] and by_name[name]["prompt"]
        assert by_name[name]["password"] is False
    assert "verification" in by_name["IRC_ALLOW_INVALID_SSL"]["description"].lower()
    assert "mitm" in by_name["IRC_ALLOW_INVALID_SSL"]["description"].lower()


def test_inert_when_core_still_ships_irc(monkeypatch, caplog):
    register_mod = _register_mod()
    monkeypatch.setattr(register_mod, "core_ships_irc", lambda: True)
    ctx = _Ctx()
    with caplog.at_level(logging.INFO, logger=register_mod.logger.name):
        register_mod.register(ctx)
    assert ctx.kwargs is None and ctx.hooks == []
    assert sum("stays inactive" in r.getMessage() for r in caplog.records) == 1


def test_core_ships_irc_detects_the_bundled_package(tmp_path, monkeypatch):
    package = tmp_path / "plugins" / "platforms" / "irc"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    assert _fake_core(monkeypatch, tmp_path).core_ships_irc() is True


def test_core_ships_irc_ignores_a_leftover_cache_dir(tmp_path, monkeypatch):
    (tmp_path / "plugins" / "platforms" / "irc" / "__pycache__").mkdir(parents=True)
    assert _fake_core(monkeypatch, tmp_path).core_ships_irc() is False
