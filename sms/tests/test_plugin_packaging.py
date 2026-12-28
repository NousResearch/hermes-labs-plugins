"""Standalone-plugin contracts: the registry entry, the env bridge, the manifest, and the inert guard on cores
that still bundle SMS (Twilio)."""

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
    return importlib.import_module("sms_plugin.register")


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


def test_registers_the_sms_platform(monkeypatch):
    register_mod = _register_mod()
    monkeypatch.setattr(register_mod, "core_ships_sms", lambda: False)
    ctx = _Ctx()
    register_mod.register(ctx)
    kw = ctx.kwargs
    assert kw["name"] == "sms" and kw["label"] == "SMS (Twilio)"
    assert kw["allowed_users_env"] == "SMS_ALLOWED_USERS" and kw["allow_all_env"] == "SMS_ALLOW_ALL_USERS"
    assert kw["cron_deliver_env_var"] == "SMS_HOME_CHANNEL"
    assert kw["listen_port"] == ("webhook_port", 8080)  # core's port-collision checks know it only from here
    assert kw["target_ref_syntax_fn"]("+15551234567")[0] == "+15551234567"
    assert kw["target_ref_syntax_fn"]("Mom") is None


@pytest.mark.plugin_registry
def test_registry_serves_the_plugin_adapter():
    from gateway.platform_registry import platform_registry

    assert platform_registry.get("sms").adapter_factory is importlib.import_module("sms_plugin.adapter").SmsAdapter


@pytest.mark.plugin_registry
def test_gateway_config_enables_sms_from_env(monkeypatch):
    """The real config loader turns the profile's env into an enabled ``platforms.sms``."""
    from gateway.config import Platform, load_gateway_config

    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "AC1")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "tok")
    monkeypatch.setenv("TWILIO_PHONE_NUMBER", "+15550000000")
    monkeypatch.setenv("SMS_HOME_CHANNEL", "+15550000001")
    pconf = load_gateway_config().platforms.get(Platform("sms"))
    assert pconf is not None and pconf.enabled
    assert pconf.home_channel is not None and pconf.home_channel.chat_id == "+15550000001"


@pytest.mark.plugin_registry
def test_sms_stays_enabled_once_the_process_hosts_another_profile(monkeypatch):
    """A standalone named profile's gateway re-reads its config unscoped after secret reads turned fail-closed:
    credentials from the service's environment still enable SMS, as they did for the bundled adapter."""
    import agent.secret_scope as ss
    from gateway.config import Platform, load_gateway_config

    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "AC1")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "tok")
    monkeypatch.setenv("TWILIO_PHONE_NUMBER", "+15550000000")
    ss.set_multiplex_active(True)
    try:
        pconf = load_gateway_config().platforms.get(Platform("sms"))
    finally:
        ss.set_multiplex_active(False)
    assert pconf is not None and pconf.enabled


def test_manifest_matches_what_register_uses():
    lines = (_ROOT / "plugin.yaml").read_text(encoding="utf-8").splitlines()
    assert "name: sms" in lines and "kind: platform" in lines
    assert set(_manifest_names("requires_env")) == set(_register_mod().platform_kwargs()["required_env"])
    assert {"SMS_WEBHOOK_URL", "SMS_WEBHOOK_PORT", "SMS_ALLOWED_USERS", "SMS_HOME_CHANNEL"} <= set(_manifest_names("optional_env"))


def test_inert_when_core_still_ships_sms(monkeypatch, caplog):
    register_mod = _register_mod()
    monkeypatch.setattr(register_mod, "core_ships_sms", lambda: True)
    ctx = _Ctx()
    with caplog.at_level(logging.INFO, logger=register_mod.logger.name):
        register_mod.register(ctx)
    assert ctx.kwargs is None and ctx.hooks == []
    assert sum("stays inactive" in r.getMessage() for r in caplog.records) == 1


def test_core_ships_sms_detects_the_bundled_package(tmp_path, monkeypatch):
    package = tmp_path / "plugins" / "platforms" / "sms"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    assert _fake_core(monkeypatch, tmp_path).core_ships_sms() is True


def test_core_ships_sms_ignores_a_leftover_cache_dir(tmp_path, monkeypatch):
    (tmp_path / "plugins" / "platforms" / "sms" / "__pycache__").mkdir(parents=True)
    assert _fake_core(monkeypatch, tmp_path).core_ships_sms() is False
