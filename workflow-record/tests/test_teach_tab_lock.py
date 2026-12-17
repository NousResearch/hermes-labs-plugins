"""One recorder per tab across processes (each profile's plugin host is its own process).

Two Teach sessions in different processes must not both record the same tab of the same browser,
however the endpoint is spelled; different tabs stay independent. The claim is an OS lock, so it
is released when the recorder thread really exits (stop, discard, save, failed attach) and when
the holding process dies, with no stale file deciding anything. A Stop whose captured events the
normalizer cannot handle must not strand the recording in ``stopping`` or keep the tab claimed.

Offline: synthetic recorders stand in for ``cdp.record_over_cdp``; the other "profile hosts" are
real child Python processes sharing one lock directory.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest

from workflow_record_plugin import target_lock
from workflow_record_plugin.session import SessionError, TeachSession

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
WS = "ws://127.0.0.1:9222/devtools/browser/0b5c-browser"


async def _recorder(ws_url, events, stop, live, target_id):
    live.update(url="https://bank.test/acct", title="Bank", ready=True)
    events.append({"t": 1000.0, "type": "click", "selector": "button#pay", "text": "Pay"})
    while not stop.is_set():
        await asyncio.sleep(0.01)


def _profile():
    return ("key-a", "alpha")


def _session(locks: Path) -> TeachSession:
    return TeachSession(profile=_profile, lock_dir=locks)


CHILD = textwrap.dedent('''
    import asyncio, importlib.util, os, sys, time
    from pathlib import Path
    root, locks, ws, tab = sys.argv[1:5]
    spec = importlib.util.spec_from_file_location("workflow_record_plugin", Path(root) / "__init__.py",
                                                  submodule_search_locations=[root])
    mod = importlib.util.module_from_spec(spec); sys.modules["workflow_record_plugin"] = mod
    spec.loader.exec_module(mod)
    from workflow_record_plugin.session import TeachSession, SessionError

    async def rec(ws_url, events, stop, live, target_id):
        live.update(url="https://bank.test/", title="Bank", ready=True)
        events.append({"t": 1000.0, "type": "click", "selector": "button#x", "text": "X"})
        while not stop.is_set():
            await asyncio.sleep(0.01)

    s = TeachSession(profile=lambda: ("key-" + tab, tab), lock_dir=Path(locks))
    try:
        st = s.start(ws, tab, rec)
    except SessionError as exc:
        print("REFUSED", exc.code, flush=True); sys.exit(0)
    print("RECORDING", st["state"], flush=True)
    for line in sys.stdin:
        cmd = line.strip()
        if cmd == "discard":
            s.discard(s.id); print("DISCARDED", flush=True)
        elif cmd == "stop":
            s.stop(s.id); print("STOPPED", flush=True)
        elif cmd == "save":
            s.save(s.id, "bank"); print("SAVED", flush=True)
        elif cmd == "exit":
            break
''')


@pytest.fixture
def child(tmp_path):
    script = tmp_path / "host.py"
    script.write_text(CHILD)
    procs = []

    def spawn(locks: Path, tab: str, ws: str = WS):
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH",)}
        env["PYTHONPATH"] = os.pathsep.join(p for p in sys.path if p)
        env["HERMES_HOME"] = str(tmp_path / f"home-{tab}-{len(procs)}")
        Path(env["HERMES_HOME"]).mkdir()
        proc = subprocess.Popen([sys.executable, str(script), str(PLUGIN_ROOT), str(locks), ws, tab],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, encoding="utf-8", env=env)
        procs.append(proc)
        return proc

    yield spawn
    for proc in procs:
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=10)
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            stream and stream.close()


def _line(proc) -> str:
    line = proc.stdout.readline().strip()
    assert line, proc.stderr.read()
    return line


def _send(proc, cmd: str) -> str:
    proc.stdin.write(cmd + "\n")
    proc.stdin.flush()
    return _line(proc)


def _start_refused(locks: Path, tab: str, ws: str = WS) -> str:
    s = _session(locks)
    try:
        s.start(ws, tab, _recorder)
    except SessionError as exc:
        return exc.code
    s.discard(s.id)
    return ""


def test_another_process_cannot_record_the_same_tab_until_the_holder_discards(tmp_path, child):
    locks = tmp_path / "locks"
    holder = child(locks, "T1")
    assert _line(holder) == "RECORDING recording"

    assert _start_refused(locks, "T1") == "tab_busy"
    # The same browser and tab, spelled another way (and carrying a relay token), is the same tab.
    assert _start_refused(locks, "t1", "ws://localhost:9222/devtools/browser/0B5C-BROWSER?token=x") == "tab_busy"
    second = child(locks, "T1")
    assert _line(second) == "REFUSED tab_busy"

    assert _send(holder, "discard") == "DISCARDED"
    assert _start_refused(locks, "T1") == ""


def test_stop_and_save_release_the_tab_only_after_the_recorder_exits(tmp_path, child):
    locks = tmp_path / "locks"
    holder = child(locks, "T1")
    assert _line(holder) == "RECORDING recording"
    assert _send(holder, "stop") == "STOPPED"
    # Stopped (preview held): the recorder thread has exited, so the tab is free again.
    assert _start_refused(locks, "T1") == ""
    assert _send(holder, "save") == "SAVED"
    assert _start_refused(locks, "T1") == ""


def test_a_crashed_host_leaves_no_stale_claim(tmp_path, child):
    locks = tmp_path / "locks"
    holder = child(locks, "T1")
    assert _line(holder) == "RECORDING recording"
    assert _start_refused(locks, "T1") == "tab_busy"
    holder.kill()  # SIGKILL on POSIX: no finally, no atexit
    holder.wait(timeout=10)
    [claim_file] = locks.iterdir()  # the dead holder left a file, not a claim
    assert _start_refused(locks, "T1") == ""
    # POSIX unlinks while locked. Windows releases the byte lock and reuses the file.
    assert list(locks.iterdir()) == ([claim_file] if os.name == "nt" else [])
    replacement = child(locks, "T1")
    assert _line(replacement) == "RECORDING recording"
    assert _start_refused(locks, "T1") == "tab_busy"


def test_different_tabs_record_side_by_side_in_separate_processes(tmp_path, child):
    locks = tmp_path / "locks"
    one, two = child(locks, "T1"), child(locks, "T2")
    assert _line(one) == "RECORDING recording"
    assert _line(two) == "RECORDING recording"
    # Same tab id in a different browser is a different tab too.
    other_browser = "ws://127.0.0.1:9333/devtools/browser/ffff-other"
    assert _start_refused(locks, "T1", other_browser) == ""
    assert _start_refused(locks, "T1") == "tab_busy"


def test_a_failed_attach_keeps_the_claim_until_its_recorder_really_exits(tmp_path):
    locks = tmp_path / "locks"
    gate = threading.Event()

    async def stuck(ws_url, events, stop, live, target_id):
        while not gate.is_set():  # a connect that ignores stop for a while
            await asyncio.sleep(0.01)

    s = _session(locks)
    with pytest.raises(SessionError) as err:
        s.start(WS, "T1", stuck, timeout=0.2)
    assert err.value.code == "attach_failed" and s.state == "idle"
    assert _start_refused(locks, "T1") == "tab_busy"  # its recorder may still attach to the tab
    gate.set()
    deadline = time.monotonic() + 5
    while _start_refused(locks, "T1") and time.monotonic() < deadline:
        time.sleep(0.05)
    assert _start_refused(locks, "T1") == ""


def test_an_unusable_stop_returns_to_idle_without_echoing_events_and_frees_the_tab(tmp_path, hermes_home):
    locks = tmp_path / "locks"
    s = _session(locks)
    rid = s.start(WS, "T1", _recorder)["id"]
    # Deep redirects now normalize safely. Use a timestamp too large to convert to float
    # to exercise the recorder's actual failure/cleanup path.
    s.events.append({"type": "navigate", "url": "https://b.test/#code=Canary", "t": 10**400})
    with pytest.raises(SessionError) as err:
        s.stop(rid)
    assert err.value.code == "stop_failed" and "Canary" not in str(err.value)
    status = s.status()
    assert status["state"] == "idle" and status["id"] == "" and "Canary" not in status["error"]
    assert not (hermes_home / "recordings").exists() or not list((hermes_home / "recordings").iterdir())
    assert _start_refused(locks, "T1") == ""
    # And the session itself can record again.
    again = s.start(WS, "T1", _recorder)
    assert again["state"] == "recording"
    s.discard(again["id"])


def test_the_claim_is_not_inherited_by_child_processes(tmp_path):
    locks = tmp_path / "locks"
    s = _session(locks)
    rid = s.start(WS, "T1", _recorder)["id"]
    sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], close_fds=False)
    try:
        s.discard(rid)
        assert _start_refused(locks, "T1") == ""
    finally:
        sleeper.kill()
        sleeper.wait(timeout=10)


def test_lock_files_name_no_endpoint_token_or_tab():
    key = target_lock.target_key("ws://u:pw@127.0.0.1:9222/devtools/browser/abc?token=SECRET", "TAB-9")
    assert len(key) == 64 and all(c in "0123456789abcdef" for c in key)
    assert key == target_lock.target_key("ws://[::1]:9222/devtools/browser/ABC", "tab-9")
    assert key != target_lock.target_key("ws://127.0.0.1:9222/devtools/browser/abc", "TAB-8")
    # No browser id: loopback spellings fold, ports and hosts still separate.
    bare = target_lock.target_key("ws://localhost:9222", "T")
    assert bare == target_lock.target_key("ws://127.0.0.1:9222/?token=x", "T")
    assert bare != target_lock.target_key("ws://127.0.0.1:9223", "T")


@pytest.mark.skipif(os.name == "nt", reason="POSIX account home from the password database")
def test_default_lock_dir_is_shared_by_profiles_with_their_own_home_and_tmpdir(tmp_path):
    code = ("import importlib.util,sys;from pathlib import Path;r=sys.argv[1];"
            "s=importlib.util.spec_from_file_location('t',Path(r)/'target_lock.py');"
            "m=importlib.util.module_from_spec(s);s.loader.exec_module(m);print(m.default_lock_dir())")
    seen = set()
    for name in ("alpha", "beta"):
        env = dict(os.environ, HOME=str(tmp_path / name / "home"), TMPDIR=str(tmp_path / name / "tmp"),
                   HERMES_HOME=str(tmp_path / name))
        out = subprocess.run([sys.executable, "-I", "-c", code, str(PLUGIN_ROOT)], env=env, text=True,
                             capture_output=True, check=True).stdout.strip()
        seen.add(out)
    assert len(seen) == 1
    assert str(tmp_path) not in seen.pop()
