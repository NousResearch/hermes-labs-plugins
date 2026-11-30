"""The bridge child process and the wakes it delivers, with a stand-in ``raft`` command on PATH."""

import asyncio
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from aiohttp import ClientSession

from agent.secret_scope import set_multiplex_active
from gateway.config import PlatformConfig
from raft_plugin.adapter import BRIDGE_TOKEN_HEADER, RaftAdapter

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the stand-in raft command is a script")


@pytest.fixture
def raft_cli(tmp_path, monkeypatch):
    """``raft_cli(body)`` installs a ``raft`` that writes its environment to ``env.json`` and then runs *body*."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    monkeypatch.setenv("RAFT_PROFILE", "agent")
    monkeypatch.setenv("HOME", str(tmp_path))
    seen = tmp_path / "env.json"

    def install(body="time.sleep(60)") -> Path:
        script = bin_dir / "raft"
        script.write_text(f"#!{sys.executable}\nimport json, os, signal, sys, time\n"
                          f"with open({str(seen) + '.part'!r}, 'w') as f: json.dump(dict(os.environ), f)\n"
                          f"os.replace({str(seen) + '.part'!r}, {str(seen)!r})\n{body}\n")
        script.chmod(0o755)
        return seen
    return install


async def until(condition, timeout=10):
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.01)


@pytest.mark.asyncio
async def test_a_wake_waits_while_hermes_is_paused():
    from agent import estop

    adapter = RaftAdapter(PlatformConfig(enabled=True, extra={"bridge_token": "t"}))
    adapter.set_message_handler(AsyncMock())
    adapter.handle_message = AsyncMock()
    adapter._spawn_bridge = lambda port: setattr(adapter, "url", f"http://127.0.0.1:{port}/wake")
    assert await adapter.connect()
    try:
        async with ClientSession() as http:
            estop.engage("maintenance")
            async with http.post(adapter.url, json={"eventId": "1"}, headers={BRIDGE_TOKEN_HEADER: "t"}) as resp:
                assert resp.status == 503 and "Retry-After" in resp.headers
            adapter.handle_message.assert_not_awaited()
            estop.disengage()
            async with http.post(adapter.url, json={"eventId": "1"}, headers={BRIDGE_TOKEN_HEADER: "t"}) as resp:
                assert resp.status == 202
            adapter.handle_message.assert_awaited_once()
    finally:
        estop.disengage()
        await adapter.disconnect()


@pytest.mark.asyncio
async def test_a_bridge_that_exits_is_reported_instead_of_staying_connected(raft_cli):
    raft_cli("sys.exit(3)")
    adapter = RaftAdapter(PlatformConfig(enabled=True))
    reported = []

    async def gateway_handler(failed):  # as the gateway does: take the adapter down, reconnect later
        reported.append((failed.fatal_error_code, failed.fatal_error_retryable))
        await failed.disconnect()
    adapter.set_fatal_error_handler(gateway_handler)
    assert await adapter.connect()
    await until(lambda: reported)
    assert reported == [("raft_bridge_exited", True)]
    await adapter.disconnect()


@pytest.mark.asyncio
async def test_a_slow_bridge_does_not_hold_up_the_gateway_when_it_stops(raft_cli):
    seen = raft_cli("signal.signal(signal.SIGTERM, lambda *_: (time.sleep(1), os._exit(0)))\n"
                    "open(sys.argv[0] + '.ready', 'w')\ntime.sleep(60)")
    adapter = RaftAdapter(PlatformConfig(enabled=True))
    assert await adapter.connect()
    await until((seen.parent / "bin" / "raft.ready").exists)
    bridge = adapter._bridge_process

    stopping = asyncio.create_task(adapter.disconnect())
    ticks = 0
    while not stopping.done():
        await asyncio.sleep(0.02)
        ticks += 1
    await stopping
    assert ticks > 10  # the loop kept running
    assert bridge.poll() == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("own, expected", [
    ({"RAFT_PROFILE": "second", "RAFT_EXPECTED_AGENT_ID": "agent-2"}, "agent-2"),
    ({"RAFT_PROFILE": "second"}, None),
], ids=["own-id", "no-id"])
async def test_a_second_profile_never_gets_the_first_ones_agent(raft_cli, tmp_path, monkeypatch, own, expected):
    from gateway.run import _profile_runtime_scope

    seen = raft_cli()
    root = tmp_path / "hermes"
    second = root / "profiles" / "second"
    second.mkdir(parents=True)
    (root / ".env").write_text("RAFT_PROFILE=first\n")
    (second / ".env").write_text("".join(f"{k}={v}\n" for k, v in own.items()))
    monkeypatch.setenv("HERMES_HOME", str(root))
    monkeypatch.setenv("RAFT_EXPECTED_AGENT_ID", "agent-1")
    monkeypatch.setenv("SLOCK_HOME", "/first/slock")
    set_multiplex_active(True)
    try:
        with _profile_runtime_scope(second):
            adapter = RaftAdapter(PlatformConfig(enabled=True))
            assert await adapter.connect()
            await until(seen.exists)
            await adapter.disconnect()
        env = json.loads(seen.read_text())
        assert (env["RAFT_PROFILE"], env.get("RAFT_EXPECTED_AGENT_ID"), env.get("SLOCK_HOME")) == ("second", expected, None)

        seen.unlink()
        with _profile_runtime_scope(root):  # the launch profile keeps what it was started with
            adapter = RaftAdapter(PlatformConfig(enabled=True))
            assert await adapter.connect()
            await until(seen.exists)
            await adapter.disconnect()
        assert json.loads(seen.read_text())["RAFT_EXPECTED_AGENT_ID"] == "agent-1"
    finally:
        set_multiplex_active(False)
