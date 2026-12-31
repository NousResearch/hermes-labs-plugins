"""Libera.Chat bans autonomous AI clients: never the suggested network, and a warning for whoever uses it."""

import importlib
from pathlib import Path

import pytest

from gateway.config import PlatformConfig

irc = importlib.import_module("irc_plugin.adapter")


@pytest.mark.parametrize("host, expected", [
    ("irc.libera.chat", True), ("IRC.Libera.Chat.", True), ("libera.chat", True),
    ("127.0.0.1", False), ("irc.oftc.net", False), ("notlibera.chat", False), ("", False)])
def test_is_libera(host, expected):
    assert irc._is_libera(host) is expected


@pytest.mark.parametrize("host, warned", [("irc.libera.chat", True), ("irc.example.org", False)])
def test_setup_suggests_another_server_and_warns_for_libera(monkeypatch, host, warned):
    from hermes_cli import cli_output

    asked, warnings = [], []
    answers = iter([host, "", "hermes-bot", "#hermes", ""])

    def answer(question, default=None, password=False):
        asked.append(question)
        return next(answers)

    monkeypatch.setattr(cli_output, "prompt", answer)
    monkeypatch.setattr(cli_output, "prompt_yes_no", lambda *_a, **_k: False)
    monkeypatch.setattr(cli_output, "print_warning", warnings.append)
    irc.interactive_setup()
    assert "libera" not in asked[0].lower()
    assert (irc._LIBERA_WARNING in warnings) is warned
    from hermes_cli.config import get_env_value
    assert get_env_value("IRC_SERVER") == host  # warned, never blocked


@pytest.mark.asyncio
@pytest.mark.parametrize("host, warned", [("irc.libera.chat", True), ("irc.example.org", False)])
async def test_connect_warns_for_libera_and_still_connects(caplog, monkeypatch, host, warned):
    monkeypatch.setattr("gateway.status.acquire_scoped_lock", lambda scope, identity, metadata=None: (True, None))
    attempts = []

    async def fake_open(host, port, *, ssl):
        attempts.append(host)
        raise OSError("no network in tests")

    monkeypatch.setattr(irc.asyncio, "open_connection", fake_open)
    adapter = irc.IRCAdapter(PlatformConfig(enabled=True, extra={"server": host, "channel": "#test"}))
    with caplog.at_level("WARNING"):
        assert await adapter.connect() is False
    assert attempts == [host]
    assert any(irc._LIBERA_WARNING in rec.getMessage() for rec in caplog.records) is warned


def test_the_manifest_does_not_suggest_libera():
    assert "libera" not in (Path(irc.__file__).parent / "plugin.yaml").read_text(encoding="utf-8").lower()
