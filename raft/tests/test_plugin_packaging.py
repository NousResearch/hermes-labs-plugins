"""Standalone-plugin contracts: the registry entry, the env bridge, the manifest, and the inert guard on cores
that still bundle Raft."""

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
    return importlib.import_module("raft_plugin.register")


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


def test_registers_the_raft_platform(monkeypatch):
    register_mod = _register_mod()
    monkeypatch.setattr(register_mod, "core_ships_raft", lambda: False)
    ctx = _Ctx()
    register_mod.register(ctx)
    kw = ctx.kwargs
    assert kw["name"] == "raft" and kw["label"] == "Raft"
    assert ctx.hooks == _manifest_names("provides_hooks")


@pytest.mark.plugin_registry
def test_registry_serves_the_plugin_adapter():
    from gateway.platform_registry import platform_registry

    assert platform_registry.get("raft").adapter_factory is importlib.import_module("raft_plugin.adapter").RaftAdapter


@pytest.mark.plugin_registry
def test_gateway_config_enables_raft_from_env(monkeypatch):
    """The real config loader turns the profile's env into an enabled ``platforms.raft``."""
    from gateway.config import Platform, load_gateway_config

    # Raft counts as available only with its CLI on PATH.
    monkeypatch.setattr(importlib.import_module("raft_plugin.adapter").shutil, "which", lambda name: f"/bin/{name}")
    monkeypatch.setenv("RAFT_PROFILE", "probe")
    pconf = load_gateway_config().platforms.get(Platform("raft"))
    assert pconf is not None and pconf.enabled


def test_manifest_matches_what_register_uses():
    lines = (_ROOT / "plugin.yaml").read_text(encoding="utf-8").splitlines()
    assert "name: raft" in lines and "kind: platform" in lines
    assert set(_manifest_names("requires_env")) == set(_register_mod().platform_kwargs()["required_env"])


def test_inert_when_core_still_ships_raft(monkeypatch, caplog):
    register_mod = _register_mod()
    monkeypatch.setattr(register_mod, "core_ships_raft", lambda: True)
    ctx = _Ctx()
    with caplog.at_level(logging.INFO, logger=register_mod.logger.name):
        register_mod.register(ctx)
    assert ctx.kwargs is None and ctx.hooks == []
    assert sum("stays inactive" in r.getMessage() for r in caplog.records) == 1


def test_core_ships_raft_detects_the_bundled_package(tmp_path, monkeypatch):
    package = tmp_path / "plugins" / "platforms" / "raft"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    assert _fake_core(monkeypatch, tmp_path).core_ships_raft() is True


def test_core_ships_raft_ignores_a_leftover_cache_dir(tmp_path, monkeypatch):
    (tmp_path / "plugins" / "platforms" / "raft" / "__pycache__").mkdir(parents=True)
    assert _fake_core(monkeypatch, tmp_path).core_ships_raft() is False
