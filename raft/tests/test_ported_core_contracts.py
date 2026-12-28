"""Contracts hermes-agent's shared suites pinned for the bundled Raft adapter, ported with it."""

import contextlib
import json
import os
import signal
import subprocess
import sys
import time

import pytest

from gateway.config import PlatformConfig


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in raft CLI is a shebang script")
def test_the_bridge_child_never_sees_hermes_credentials(tmp_path, monkeypatch):
    from raft_plugin import adapter as raft

    out = tmp_path / "seen.json"
    names = ["TELEGRAM_BOT_TOKEN", "OPENAI_API_KEY", "RAFT_PROFILE", "RAFT_CHANNEL_TOKEN"]
    probe = tmp_path / "raft"
    probe.write_text(f"#!{sys.executable}\nimport json, os, sys\n"
                     f"json.dump({{'argv': sys.argv[1:], **{{n: os.environ.get(n) for n in {names!r}}}}}, open({str(out)!r}, 'w'))\n")
    probe.chmod(0o755)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:fake")
    monkeypatch.setenv("OPENAI_API_KEY", "fake")
    monkeypatch.setenv("RAFT_PROFILE", "probe")
    monkeypatch.setattr(raft.shutil, "which", lambda name: str(probe))
    adapter = raft.RaftAdapter(PlatformConfig(enabled=True, extra={"bridge_token": "bridge-own", "port": 0}))
    adapter._spawn_bridge(4321)
    adapter._bridge_process.wait(timeout=30)
    seen = json.loads(out.read_text())
    assert seen["TELEGRAM_BOT_TOKEN"] is None and seen["OPENAI_API_KEY"] is None
    assert seen["RAFT_CHANNEL_TOKEN"] == "bridge-own" and seen["RAFT_PROFILE"] == "probe"
    assert seen["argv"][:4] == ["--profile", "probe", "agent", "bridge"]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX process groups")
def test_stop_releases_the_bridge_it_stopped(monkeypatch):
    from hermes_cli import process_identity
    from raft_plugin import adapter as raft

    released = []
    monkeypatch.setattr(process_identity, "release_process_groups", lambda pgids: released.append(list(pgids)))
    bridge = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], start_new_session=True)
    adapter = raft.RaftAdapter.__new__(raft.RaftAdapter)
    adapter._bridge_process = bridge
    try:
        adapter._stop_bridge()
        assert bridge.poll() is not None and released == [[bridge.pid]]
    finally:
        if bridge.poll() is None:
            bridge.kill()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX process groups")
def test_a_stopped_bridge_whose_child_survived_stays_covered(monkeypatch, tmp_path):
    """A helper that ignores TERM keeps the bridge's group alive: the group is not released, and the check probes
    once (timeout=0) because ``disconnect()`` runs it on the event loop."""
    from hermes_cli import process_identity
    from raft_plugin import adapter as raft

    released, timeouts = [], []
    monkeypatch.setattr(process_identity, "release_process_groups", lambda pgids: released.append(list(pgids)))
    real_release = raft.release_process_group_once_empty
    monkeypatch.setattr(raft, "release_process_group_once_empty",
                        lambda pgid, **kw: timeouts.append(kw.get("timeout")) or real_release(pgid, **kw))
    receipt = tmp_path / "helper.pid"
    bridge = subprocess.Popen(
        ["sh", "-c", f"(trap '' TERM; echo up > {receipt}; exec sleep 60) & exec sleep 60"],
        stdin=subprocess.DEVNULL, start_new_session=True)
    adapter = raft.RaftAdapter.__new__(raft.RaftAdapter)
    adapter._bridge_process = bridge
    try:
        deadline = time.monotonic() + 15
        while not receipt.exists():
            assert time.monotonic() < deadline
            time.sleep(0.02)
        adapter._stop_bridge()
        assert timeouts == [0] and bridge.poll() is not None and released == []
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(bridge.pid, signal.SIGKILL)
        bridge.wait(timeout=10)
