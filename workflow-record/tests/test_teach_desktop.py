"""The Desktop "Teach a task" backend, driven through its real routes (dashboard/plugin_api.py).

The live test runs a real headless Chromium with two tabs: the form being taught and an
unrelated tab. It records the form tab only, types into both, stops, and checks the preview
holds only the chosen tab's steps with the password masked, that hiding a value in the preview
keeps it out of the saved file, and that discarding writes nothing. Skipped without a browser.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

PLUGIN_ROOT = Path(__file__).resolve().parents[1]


def _live_helpers():
    """The browser finder and user-like CDP driver from test_live_browser.py (loaded by path:
    the suite runs with --import-mode=importlib, and ``tests`` on PYTHONPATH is core's)."""
    spec = importlib.util.spec_from_file_location("wr_live_browser_helpers", Path(__file__).with_name("test_live_browser.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.BROWSER, module.Driver


BROWSER, Driver = _live_helpers()
PASSWORD = "harmless-demo-password-77"

FORM = """<!doctype html><title>Signup</title>
<form onsubmit="event.preventDefault()">
  <input id="email" name="email" type="email">
  <input name="pw" type="password" autocomplete="new-password">
  <button id="go" type="submit">Sign up</button>
</form>"""
NOTES = """<!doctype html><title>Notes</title><textarea id="diary" name="diary"></textarea>"""


@pytest.fixture
def api():
    spec = importlib.util.spec_from_file_location("wr_plugin_api_under_test", PLUGIN_ROOT / "dashboard" / "plugin_api.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    _cdp, session = module._plugin()
    session.SESSION.discard(session.SESSION.status()["id"])
    app = FastAPI()
    app.include_router(module.router, prefix="/api/plugins/workflow-record")
    yield TestClient(app), session
    session.SESSION.discard(session.SESSION.status()["id"])


def test_save_and_discard_refuse_without_a_recording(api, hermes_home):
    client, _ = api
    assert client.get("/api/plugins/workflow-record/status").json()["state"] == "idle"
    refused = client.post("/api/plugins/workflow-record/save", json={})
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "no_preview"
    assert client.post("/api/plugins/workflow-record/discard", json={"recording": ""}).json()["state"] == "idle"
    assert not (hermes_home / "recordings").exists()


@pytest.fixture
def two_tabs(tmp_path, monkeypatch):
    if BROWSER is None:
        pytest.skip("no Chromium-family browser on this host")
    import subprocess
    import time
    import urllib.request

    site = tmp_path / "site"
    site.mkdir()
    (site / "form.html").write_text(FORM, encoding="utf-8")
    (site / "notes.html").write_text(NOTES, encoding="utf-8")
    profile = tmp_path / "chrome-profile"
    args = [BROWSER, "--headless=new", f"--user-data-dir={profile}", "--remote-debugging-port=0",
            "--no-first-run", "--no-default-browser-check", "--disable-gpu", (site / "notes.html").as_uri()]
    if sys.platform.startswith("linux"):
        args.insert(1, "--no-sandbox")
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    port_file = profile / "DevToolsActivePort"
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and not (port_file.is_file() and len(port_file.read_text().split()) >= 2):
        time.sleep(0.1)
    if not port_file.is_file():
        proc.kill()
        pytest.skip("browser did not open a DevTools port")
    port = port_file.read_text().split()[0]
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    opener.open(urllib.request.Request(f"http://127.0.0.1:{port}/json/new?{(site / 'form.html').as_uri()}", method="PUT"), timeout=10)
    while time.monotonic() < deadline:
        pages = [t for t in json.loads(opener.open(f"http://127.0.0.1:{port}/json/list", timeout=5).read())
                 if t.get("type") == "page"]
        if {p["url"].rsplit("/", 1)[-1] for p in pages} >= {"form.html", "notes.html"}:
            break
        time.sleep(0.1)
    monkeypatch.setenv("BROWSER_CDP_URL", f"http://127.0.0.1:{port}")
    yield port
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


def _driver_for(port: str, url_tail: str) -> Driver:
    """A user-like CDP driver attached to the tab whose URL ends with ``url_tail``."""
    import urllib.request

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    ws = json.loads(opener.open(f"http://127.0.0.1:{port}/json/version", timeout=5).read())["webSocketDebuggerUrl"]
    driver = Driver.__new__(Driver)
    from websockets.sync.client import connect

    driver.ws = connect(ws, max_size=None, proxy=None)
    driver.next_id = 0
    target = next(t for t in driver.call("Target.getTargets")["targetInfos"] if t["url"].endswith(url_tail))
    driver.call("Target.activateTarget", {"targetId": target["targetId"]})
    driver.sid = driver.call("Target.attachToTarget", {"targetId": target["targetId"], "flatten": True})["sessionId"]
    driver.call("Runtime.enable", session=True)
    return driver


def test_only_the_chosen_tab_is_recorded_masked_and_discard_sends_nothing(api, two_tabs, hermes_home):
    client, _ = api
    base = "/api/plugins/workflow-record"
    tabs = client.get(f"{base}/tabs").json()
    assert tabs["error"] == ""
    form = next(t for t in tabs["tabs"] if t["url"].endswith("form.html"))
    assert any(t["url"].endswith("notes.html") for t in tabs["tabs"])

    started = client.post(f"{base}/start", json={"tab": form["id"]})
    assert started.status_code == 200, started.text
    assert started.json()["state"] == "recording" and started.json()["tab"]["url"] == form["url"]
    rid = started.json()["id"]
    assert client.post(f"{base}/start", json={"tab": form["id"]}).json()["detail"]["code"] == "busy"

    user = _driver_for(two_tabs, "form.html")
    try:
        user.wait_for("!!window.__hermesRecorderInstalled")
        user.click("#email")
        user.type("demo@example.test")
        user.click("input[name=pw]")
        user.type(PASSWORD)
        user.click("#go")
    finally:
        user.close()
    other = _driver_for(two_tabs, "notes.html")  # the user switches tabs and keeps working
    try:
        other.click("#diary")
        other.type("private diary line")
        other.eval("document.querySelector('#diary').blur()")
    finally:
        other.close()

    preview = client.post(f"{base}/stop", json={"recording": rid}).json()
    assert preview["state"] == "preview"
    steps = preview["preview"]["steps"]
    dumped = json.dumps(preview)
    assert "private diary line" not in dumped and "notes.html" not in dumped
    assert PASSWORD not in dumped
    inputs = {s["selector"].rsplit(" > ", 1)[-1]: s for s in steps if s["type"] == "input"}
    assert inputs["input#email"]["value"] == "demo@example.test" and not inputs["input#email"]["masked"]
    pw = next(s for k, s in inputs.items() if "pw" in k)
    assert pw["masked"] and pw["value"].startswith("{SECRET:")

    # Cancelling the preview writes nothing and leaves nothing to send.
    assert client.post(f"{base}/discard", json={"recording": rid}).json()["state"] == "idle"
    assert not (hermes_home / "recordings").exists() or not any((hermes_home / "recordings").iterdir())
    assert client.post(f"{base}/save", json={"recording": rid}).status_code == 409


def test_values_hidden_in_the_preview_never_reach_the_saved_file(api, two_tabs, hermes_home):
    client, _ = api
    base = "/api/plugins/workflow-record"
    form = next(t for t in client.get(f"{base}/tabs").json()["tabs"] if t["url"].endswith("form.html"))
    started = client.post(f"{base}/start", json={"tab": form["id"]})
    assert started.status_code == 200
    rid = started.json()["id"]
    user = _driver_for(two_tabs, "form.html")
    try:
        user.wait_for("!!window.__hermesRecorderInstalled")
        user.click("#email")
        user.type("account-4421@example.test")
        user.click("#go")
    finally:
        user.close()
    steps = client.post(f"{base}/stop", json={"recording": rid}).json()["preview"]["steps"]
    email = next(s for s in steps if s["type"] == "input")

    saved = client.post(f"{base}/save", json={"recording": rid, "slug": "signup", "redact": [email["index"]]}).json()
    path = Path(saved["path"])
    assert path.parent == hermes_home / "recordings"
    text = path.read_text(encoding="utf-8")
    assert "account-4421" not in text and "{SECRET:hidden-" in text
    assert saved["learn"].startswith("/learn the browser workflow recorded in ") and str(path) in saved["learn"]
    assert client.get(f"{base}/status").json()["state"] == "idle"
