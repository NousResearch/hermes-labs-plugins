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
