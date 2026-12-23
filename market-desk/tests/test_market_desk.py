"""The Hermes side, offline: settings, the worker process, and what the tools hand back.

The worker itself needs its own environment, so its checks live in ``evals/ci.sh``.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() != ROOT]  # the plugin's own modules must not shadow core

STUB = """
import json, os, sys
for line in sys.stdin:
    r = json.loads(line)
    if r["op"] == "die":
        os._exit(1)
    ok = r["op"] != "refuse"
    print(json.dumps({"id": r["id"], "ok": ok, "error": "no such company", "result":
          {"env": dict(os.environ), "args": r["args"], "email": r["email"], "pid": os.getpid()}}), flush=True)
"""


@pytest.fixture
def plugin(tmp_path, monkeypatch):
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    spec = importlib.util.spec_from_file_location("market_desk_plugin", ROOT / "__init__.py",
                                                  submodule_search_locations=[str(ROOT)])
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "market_desk_plugin", module)
    monkeypatch.delitem(sys.modules, "market_desk_plugin.desk", raising=False)
    spec.loader.exec_module(module)
    yield module
    for worker in module.desk._workers.values():
        worker.proc.kill()
        worker.proc.wait()


@pytest.fixture
def stubbed(plugin, tmp_path, monkeypatch):
    (tmp_path / "worker.py").write_text(STUB, encoding="utf-8")
    monkeypatch.setattr(plugin.desk, "RUNTIME", tmp_path)
    monkeypatch.setattr(plugin.desk, "python", lambda: Path(sys.executable))
    return plugin


class Host:
    def __init__(self, surface):
        self.tools, self.surface = {}, surface

    def register_tool(self, name, handler, **_):
        self.tools[name] = lambda args: json.loads(handler(args))

    def register_cli_command(self, *_, **__):
        pass

    def session_surface(self):
        return self.surface

    def session_cwd(self):
        return ""


def tools(plugin, surface="cli"):
    host = Host(surface)
    plugin.register(host)
    return host.tools


def test_worker_never_sees_keys_or_the_users_home(stubbed, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-secret")
    stubbed.desk.save_settings(email="me@example.com")
    got = stubbed.desk.call("anything", a=1)
    assert got["args"] == {"a": 1} and got["email"] == "me@example.com"
    assert "sk-secret" not in json.dumps(got["env"])
    assert Path(got["env"]["HOME"]).is_relative_to(stubbed.desk.data_dir())


def test_a_dead_worker_is_started_again_and_a_refusal_is_plain_text(stubbed):
    first = stubbed.desk.call("x")["pid"]
    with pytest.raises(stubbed.desk.DeskError, match="worker.log"):
        stubbed.desk.call("die")
    assert stubbed.desk.call("x")["pid"] != first
    assert tools(stubbed)["market_data"]({"symbols": ["ZZZZ"]})["args"]["symbols"] == ["ZZZZ"]
    with pytest.raises(stubbed.desk.DeskError, match="no such company"):
        stubbed.desk.call("refuse")


def test_before_setup_every_tool_says_how_to_set_up(plugin, monkeypatch):
    monkeypatch.setattr(plugin.desk, "python", lambda: None)
    for name in ("market_data", "market_search", "market_sql", "market_cite"):
        assert "hermes market-desk setup" in tools(plugin)[name]({})["error"]


def test_only_desktop_is_told_to_draw_the_source_card(plugin, monkeypatch):
    board = {"id": "0123456789", "sources": [{"title": "NVDA 10-Q", "section": "Item 2", "url": "https://www.sec.gov/x"}]}
    monkeypatch.setattr(plugin.desk, "call", lambda op, **_: board)
    show = tools(plugin, "desktop")["market_cite"]({})["show"]
    assert '::market-desk{board="0123456789"}' in show and "[1](#/market-desk?s=0123456789-1)" in show
    page = (ROOT / "desktop" / "plugin.js").read_text(encoding="utf-8")  # the page listens for exactly that link
    assert 'a[href^="#/market-desk?s="]' in page
    elsewhere = tools(plugin, "telegram")["market_cite"]({})
    assert "::market-desk" not in elsewhere["show"] and "https://www.sec.gov/x" in elsewhere["sources"][0]


def test_settings_and_files_refuse_what_cannot_work(plugin, tmp_path):
    desk = plugin.desk
    for bad in ("nope", "1+me@users.noreply.github.com"):
        with pytest.raises(desk.DeskError):
            desk.save_settings(email=bad)
    with pytest.raises(desk.DeskError):
        desk.save_settings(watchlist=["../etc"])
    assert desk.save_settings(watchlist=["nvda", "NVDA", "brk-b"])["watchlist"] == ["NVDA", "BRK-B"]
    (tmp_path / ".env").write_text("KEY=1", encoding="utf-8")
    with pytest.raises(desk.DeskError, match="not .env|not this file"):
        desk.add_file(str(tmp_path / ".env"))
