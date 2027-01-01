"""Drafting must not depend on the caller's context carrying a profile secret scope.

PTB dispatches this plugin's handlers from the adapter's polling task. In a
multiplexed gateway that task never carries the profile scope, so
``ctx.llm.complete`` hits ``get_secret`` with no scope bound ->
``UnscopedSecretError`` ("Hermes could not read this profile's … API key"), and
every draft fails with "an internal profile-scoping bug".

``_with_profile_secret_scope`` binds the active profile's scope for the call and
resets it afterwards; when a scope is already bound (a gateway per-turn handler)
it is a no-op.
"""

from __future__ import annotations

import sys
import types

import pytest

from telegram_business_plugin import _with_profile_secret_scope


class _FakeSecretScope:
    """Stands in for ``agent.secret_scope`` in a standalone plugin checkout."""

    def __init__(self, active: bool):
        self.scope = object() if active else None
        self.calls: list[tuple] = []

    # -- the four functions the plugin imports ---------------------------
    def current_secret_scope(self):
        return self.scope

    def build_profile_secret_scope(self, home):
        self.calls.append(("build", str(home)))
        return {"HERMES_FAKE_KEY": "1"}

    def set_secret_scope(self, mapping, *, profile_home=None):
        self.calls.append(("set", mapping, profile_home))
        self.scope = mapping
        return "token"

    def reset_secret_scope(self, token):
        self.calls.append(("reset", token))
        self.scope = None

    def install(self, monkeypatch):
        mod = types.ModuleType("agent.secret_scope")
        for name in (
            "current_secret_scope",
            "build_profile_secret_scope",
            "set_secret_scope",
            "reset_secret_scope",
        ):
            setattr(mod, name, getattr(self, name))
        pkg = types.ModuleType("agent")
        pkg.secret_scope = mod
        monkeypatch.setitem(sys.modules, "agent", pkg)
        monkeypatch.setitem(sys.modules, "agent.secret_scope", mod)


def test_binds_the_profile_scope_when_none_is_bound(monkeypatch, tmp_path):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    fake = _FakeSecretScope(active=False)
    fake.install(monkeypatch)

    assert _with_profile_secret_scope(lambda: "draft text") == "draft text"

    kinds = [c[0] for c in fake.calls]
    assert kinds == ["build", "set", "reset"]
    assert fake.calls[1][2] == str(tmp_path)  # profile_home matches the home used
    assert fake.scope is None  # the token was reset after the call


def test_leaves_an_existing_scope_alone(monkeypatch):
    fake = _FakeSecretScope(active=True)
    fake.install(monkeypatch)

    assert _with_profile_secret_scope(lambda: "ok") == "ok"
    assert fake.calls == []


def test_resets_the_scope_when_the_call_raises(monkeypatch, tmp_path):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    fake = _FakeSecretScope(active=False)
    fake.install(monkeypatch)

    def boom():
        raise RuntimeError("provider down")

    with pytest.raises(RuntimeError, match="provider down"):
        _with_profile_secret_scope(boom)

    assert fake.calls[-1][0] == "reset"
    assert fake.scope is None
