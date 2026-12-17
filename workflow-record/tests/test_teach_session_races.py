"""Teach session transitions under concurrency, and requests from a window showing an old recording.

``start`` and ``stop`` wait for the browser with the session lock released. A Discard landing in
that wait (from this window or another) must win: the late start/stop may only end its own
recorder, never revive the discarded recording or overwrite the one that replaced it. And
stop/discard/save must name the recording they act on, so a stale window cannot stop, drop or
save someone else's newer recording.

Offline: a synthetic recorder stands in for ``cdp.record_over_cdp`` (no browser, no network).
The Desktop half's status ordering and request identity run plugin.js under Node (SDK stubbed).
"""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest

from workflow_record_plugin.session import SessionError, TeachSession


class FakeRecorder:
    """Becomes ready once ``gate`` is set; after stop, lingers ``linger`` s before detaching."""

    def __init__(self, gate: bool = True, linger: float = 0.0, title: str = "Tab"):
        self.gate = threading.Event()
        if gate:
            self.gate.set()
        self.linger = linger
        self.title = title
        self.stop_event: threading.Event | None = None

    async def __call__(self, ws_url, events, stop, live, target_id):
        self.stop_event = stop
        while not self.gate.is_set():
            if stop.is_set():
                return
            await asyncio.sleep(0.01)
        live.update(url=f"https://example.test/{self.title}", title=self.title, ready=True)
        events.append({"t": 1000.0, "type": "click", "selector": f"button#{self.title}", "text": self.title})
        while not stop.is_set():
            await asyncio.sleep(0.01)
        await asyncio.sleep(self.linger)


def _in_thread(fn, *args, **kwargs):
    box: dict = {}

    def run():
        try:
            box["value"] = fn(*args, **kwargs)
        except BaseException as exc:  # noqa: BLE001 - inspected by the test
            box["error"] = exc

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, box


def _wait_state(session: TeachSession, state: str) -> dict:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        status = session.status()
        if status["state"] == state:
            return status
        time.sleep(0.01)
    raise AssertionError(f"never reached {state}: {session.status()}")


def test_discard_during_start_or_stop_wins_and_never_touches_the_next_recording(hermes_home):
    s = TeachSession()

    # Discard while the first start is still attaching, then start a second recording.
    first = FakeRecorder(gate=False, title="first")
    thread, box = _in_thread(s.start, "ws://synthetic", "T1", first, timeout=2.0)
    starting = _wait_state(s, "starting")
    assert starting["id"] and s.discard(starting["id"])["state"] == "idle"
    second = s.start("ws://synthetic", "T2", FakeRecorder(title="second"))
    first.gate.set()  # the first tab finally answers: too late
    thread.join(5)
    assert isinstance(box.get("error"), SessionError) and box["error"].code == "discarded"
    assert first.stop_event is not None and first.stop_event.is_set()
    now = s.status()
    assert (now["state"], now["id"], now["tab"]["id"]) == ("recording", second["id"], "T2")

    # Discard while that recording is stopping, then start a third: the late stop must not turn
    # the third recording into a preview of the second one.
    s.discard(second["id"])
    slow = FakeRecorder(linger=0.4, title="slow")
    slow_rec = s.start("ws://synthetic", "T3", slow)
    thread, box = _in_thread(s.stop, slow_rec["id"])
    _wait_state(s, "stopping")
    assert s.discard(slow_rec["id"])["state"] == "idle"
    third = s.start("ws://synthetic", "T4", FakeRecorder(title="third"))
    thread.join(5)
    assert isinstance(box.get("error"), SessionError) and box["error"].code == "discarded"
    now = s.status()
    assert (now["state"], now["id"], now["tab"]["id"]) == ("recording", third["id"], "T4")
    assert "preview" not in now
    s.discard(third["id"])
    assert not (hermes_home / "recordings").exists()


def test_stop_discard_and_save_refuse_a_recording_that_was_replaced(hermes_home):
    s = TeachSession()
    old = s.start("ws://synthetic", "T1", FakeRecorder(title="old"))
    s.discard(old["id"])
    new = s.start("ws://synthetic", "T2", FakeRecorder(title="new"))
    rev = s.status()["rev"]

    for call in (lambda: s.stop(old["id"]), lambda: s.discard(old["id"]), lambda: s.discard(""),
                 lambda: s.stop("")):
        with pytest.raises(SessionError) as refused:
            call()
        assert refused.value.code == "stale"
    assert (s.status()["state"], s.status()["id"], s.status()["rev"]) == ("recording", new["id"], rev)

    preview = s.stop(new["id"])
    assert preview["state"] == "preview" and preview["rev"] > rev
    for stale in (old["id"], "", "made-up"):
        with pytest.raises(SessionError) as refused:
            s.save(stale, "x")
        assert refused.value.code == "stale"
    assert not (hermes_home / "recordings").exists()
    saved = s.save(new["id"], "x")
    assert Path(saved["path"]).is_file() and s.status()["state"] == "idle"


PLUGIN_JS = Path(__file__).resolve().parents[1] / "desktop" / "plugin.js"
NODE = shutil.which("node")
HARNESS = r"""
import { registerHooks } from 'node:module'
const stubs = {
  '@hermes/plugin-sdk': `
    const atom = v => { let x = v; return { get: () => x, set: n => { x = n }, subscribe: () => () => {} } }
    export { atom }
    export const host = {}
    export const Badge = 'Badge', Button = 'Button', Codicon = 'Codicon'
    export const COMPOSER_AREAS = { underside: 'u' }, TITLEBAR_AREAS = { right: 'r' }
    export const PALETTE_AREA = 'p', ROUTES_AREA = 'routes', SIDEBAR_NAV_AREA = 'nav'
    export const usePluginI18n = () => k => k, useValue = a => a.get()`,
  react: 'export const useCallback = f => f, useEffect = () => {}, useState = v => [v, () => {}]',
  'react/jsx-runtime': 'export const jsx = () => null, jsxs = () => null'
}
registerHooks({
  resolve: (spec, ctx, next) => (spec in stubs ? { url: 'stub:' + spec, shortCircuit: true } : next(spec, ctx)),
  load: (url, ctx, next) =>
    url.startsWith('stub:') ? { format: 'module', source: stubs[url.slice(5)], shortCircuit: true } : next(url, ctx)
})
const { isNewerStatus, teachRequest } = await import(process.argv[2])
const shown = { instance: 'A', rev: 7, id: 'r1', state: 'preview' }
const calls = []
const ctx = { rest: (path, opts) => { calls.push([path, opts]); return Promise.resolve({}) } }
await teachRequest(ctx, '/save', shown, { slug: 's', recording: 'forged', redact: [1] })
await teachRequest(ctx, '/discard', { ...shown, id: 'r2' })
console.log(JSON.stringify({
  legacy: isNewerStatus(null, { state: 'idle' }),
  missingId: isNewerStatus(null, { instance: 'B', rev: 2, state: 'recording' }),
  olderPoll: isNewerStatus(shown, { ...shown, rev: 5, state: 'recording' }),
  sameRev: isNewerStatus(shown, { ...shown }),
  newer: isNewerStatus(shown, { ...shown, rev: 9, state: 'idle' }),
  restarted: isNewerStatus(shown, { instance: 'B', rev: 1, state: 'idle' }),
  junk: isNewerStatus(shown, { detail: 'x' }),
  calls
}))
"""


def test_desktop_drops_out_of_order_status_and_names_the_shown_recording(tmp_path):
    if not NODE:
        pytest.skip("node not on PATH")
    harness = tmp_path / "harness.mjs"
    harness.write_text(HARNESS, encoding="utf-8")
    proc = subprocess.run([NODE, str(harness), PLUGIN_JS.as_uri()], capture_output=True, text=True,
                          encoding="utf-8", timeout=60, stdin=subprocess.DEVNULL)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    # A poll answered before a Stop/Save must not flip the page back to the older state.
    assert out["legacy"] is False and out["missingId"] is False
    assert out["olderPoll"] is False and out["junk"] is False
    assert out["sameRev"] is True and out["newer"] is True and out["restarted"] is True
    # Every mutation carries the id of the recording on screen, and a caller cannot override it.
    assert out["calls"] == [
        ["/save", {"method": "POST", "body": {"slug": "s", "recording": "r1", "redact": [1]}}],
        ["/discard", {"method": "POST", "body": {"recording": "r2"}}],
    ]
