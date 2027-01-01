"""A Teach recording belongs to the profile that started it, even on a shared backend.

One gateway can serve several profiles (a ``?profile=`` selection binds another home for the
request), and the Desktop page follows the focused chat's agent, so the same in-process recorder can
be asked about by profile B while profile A is recording. B must not see A's tab, steps or preview,
nor stop, discard or save A's recording; A still can, and the file lands in A's home. The save
answer names the owning profile so the Desktop handoff goes to that agent, not whichever is focused.

Offline: a synthetic recorder stands in for ``cdp.record_over_cdp``; profiles are two temp homes.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

PLUGIN_ROOT = Path(__file__).resolve().parents[1]


async def _recorder(ws_url, events, stop, live, target_id):
    live.update(url="https://bank.test/acct/4242", title="Bank A", ready=True)
    events.append({"t": 1000.0, "type": "click", "selector": "button#pay", "text": "Pay"})
    while not stop.is_set():
        await asyncio.sleep(0.01)


@pytest.fixture
def homes(tmp_path):
    root = tmp_path / "root"
    a, b = root / "profiles" / "alpha", root / "profiles" / "beta"
    a.mkdir(parents=True)
    b.mkdir(parents=True)
    return a, b


@pytest.fixture
def client(monkeypatch):
    spec = importlib.util.spec_from_file_location("wr_plugin_api_owner", PLUGIN_ROOT / "dashboard" / "plugin_api.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    cdp, session = module._plugin()
    monkeypatch.setattr(cdp, "resolve_endpoint", lambda _arg: ("ws://synthetic", "test", ""))
    monkeypatch.setattr(cdp, "record_over_cdp", _recorder)
    fresh = session.TeachSession()
    monkeypatch.setattr(session, "SESSION", fresh)
    app = FastAPI()
    app.include_router(module.router, prefix="/api/plugins/workflow-record")
    yield TestClient(app), fresh
    fresh._stop.set()


def _as(monkeypatch, home: Path) -> None:
    monkeypatch.setenv("HERMES_HOME", str(home))


def test_another_profile_cannot_see_or_act_on_the_recording_and_the_owner_still_saves(client, homes, monkeypatch):
    http, _session = client
    base = "/api/plugins/workflow-record"
    a, b = homes

    _as(monkeypatch, a)
    started = http.post(f"{base}/start", json={"tab": "T1"}).json()
    rid = started["id"]
    assert started["state"] == "recording" and started["profile"] == "alpha"

    # Same backend, request now scoped to profile beta (route/profile switched in Desktop).
    _as(monkeypatch, b)
    seen = http.get(f"{base}/status").json()
    assert seen["state"] == "idle" and seen["elsewhere"] is True
    assert seen["id"] == "" and seen["tab"] == {} and seen["events"] == 0 and "preview" not in seen
    assert "Bank A" not in str(seen) and "4242" not in str(seen) and "alpha" not in str(seen)
    for path, body in (("/stop", {"recording": rid}), ("/discard", {"recording": rid}),
                       ("/save", {"recording": rid, "slug": "x"}), ("/start", {"tab": "T9"})):
        refused = http.post(base + path, json=body)
        assert refused.status_code == 409, path
        assert refused.json()["detail"]["code"] == "other_profile", path
        assert "Bank A" not in refused.text and "alpha" not in refused.text
    # A discard naming nothing is not a free pass to see or drop someone else's recording.
    assert http.post(f"{base}/discard", json={"recording": ""}).status_code == 409

    _as(monkeypatch, a)
    assert http.get(f"{base}/status").json()["state"] == "recording"
    preview = http.post(f"{base}/stop", json={"recording": rid}).json()
    assert preview["state"] == "preview" and preview["preview"]["steps"]

    _as(monkeypatch, b)
    assert "preview" not in http.get(f"{base}/status").json()
    refused = http.post(f"{base}/save", json={"recording": rid, "slug": "x"})
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "other_profile"
    assert not (b / "recordings").exists()

    _as(monkeypatch, a)
    saved = http.post(f"{base}/save", json={"recording": rid, "slug": "bank"}).json()
    assert Path(saved["path"]).parent == a / "recordings" and Path(saved["path"]).is_file()
    assert saved["profile"] == "alpha"
    assert not (b / "recordings").exists()

    # Ownership ends with the recording: beta may now start its own.
    _as(monkeypatch, b)
    mine = http.post(f"{base}/start", json={"tab": "T2"}).json()
    assert mine["state"] == "recording" and mine["profile"] == "beta"
    http.post(f"{base}/discard", json={"recording": mine["id"]})


def test_default_home_is_named_default(client, tmp_path, monkeypatch):
    http, _session = client
    home = tmp_path / "plain-home"
    home.mkdir()
    _as(monkeypatch, home)
    started = http.post("/api/plugins/workflow-record/start", json={"tab": "T1"}).json()
    assert started["profile"] == "default"
    http.post("/api/plugins/workflow-record/discard", json={"recording": started["id"]})


PLUGIN_JS = PLUGIN_ROOT / "desktop" / "plugin.js"
NODE = shutil.which("node")
HARNESS = r"""
import { registerHooks } from 'node:module'
const stubs = {
  '@hermes/plugin-sdk': `
    const atom = v => { let x = v; const subs = new Set()
      return { get: () => x, set: n => { x = n; subs.forEach(f => f(n)) },
               subscribe: f => (subs.add(f), f(x), () => subs.delete(f)), listen: f => (subs.add(f), () => subs.delete(f)) } }
    export { atom }
    export const host = { notes: [] }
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
const sdk = await import('@hermes/plugin-sdk')
const plugin = await import(process.argv[2])
const { savedOwner } = plugin
const { host, atom } = sdk
const owner = atom({ profile: 'alpha', connectionId: 'local' })
host.state = { focusedSessionOwner: owner }
host.notify = n => host.notes.push(n)
// Each /status call waits until the test answers it, so answers can arrive out of order.
const pending = []
const chips = []
const ctx = {
  i18n: { register: () => {}, t: k => k },
  registerMany: items => { chips.push(items.map(i => i.id)); return () => chips.push(['disposed']) },
  onDispose: () => {},
  setInterval: () => 0,
  rest: path => new Promise(resolve => pending.push({ path, resolve }))
}
plugin.default.register(ctx)
const tick = () => new Promise(r => setTimeout(r, 0))
const A = { id: 'r1', instance: 'I', state: 'recording', tab: { title: 'Bank A' }, events: 1, error: '', profile: 'alpha' }
// Profile alpha's status is asked first; the user switches to beta before it answers.
owner.set({ profile: 'beta', connectionId: 'local' })
const [asAlpha, asBeta] = pending
asBeta.resolve({ id: '', rev: 5, instance: 'I', state: 'idle', tab: {}, events: 0, error: '', elsewhere: true })
await tick()
asAlpha.resolve({ ...A, rev: 5 })
await tick()
const chipsWhileBeta = chips.flat().filter(id => id.startsWith('recording')).length
// Back to alpha: its recording is shown again (and can be stopped/saved from there).
owner.set({ profile: 'alpha', connectionId: 'local' })
pending[2].resolve({ ...A, rev: 6 })
await tick()
console.log(JSON.stringify({
  statusCalls: pending.map(p => p.path),
  chipsWhileBeta,
  chipsAfterAlpha: chips.flat().filter(id => id.startsWith('recording')).length,
  bound: savedOwner({ profile: 'beta', connectionId: 'c1' }, { profile: 'alpha', path: 'p' }),
  legacy: savedOwner({ profile: 'beta', connectionId: 'c1' }, { path: 'p' }),
  noFocus: savedOwner(null, { profile: 'alpha' })
}))
"""


def test_desktop_drops_the_old_profiles_status_and_hands_off_to_the_bound_profile(tmp_path):
    if not NODE:
        pytest.skip("node not on PATH")
    harness = tmp_path / "harness.mjs"
    harness.write_text(HARNESS, encoding="utf-8")
    proc = subprocess.run([NODE, str(harness), PLUGIN_JS.as_uri()], capture_output=True, text=True,
                          encoding="utf-8", timeout=60, stdin=subprocess.DEVNULL)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    # The switch re-reads the recorder at once, and alpha's late answer never paints beta's page.
    assert out["statusCalls"] == ["/status", "/status", "/status"]
    assert out["chipsWhileBeta"] == 0
    assert out["chipsAfterAlpha"] == 2
    # The handoff goes to the profile the backend bound, on the connection the save rode.
    assert out["bound"] == {"profile": "alpha", "connectionId": "c1"}
    assert out["legacy"] == {"profile": "beta", "connectionId": "c1"}
    assert out["noFocus"] == {"profile": "alpha", "connectionId": ""}
