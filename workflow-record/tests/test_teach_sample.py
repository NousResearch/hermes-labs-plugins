"""Try a recording on a read-only sample page before trusting it (``/sample`` on the Teach backend).

The sample run never loads, clicks, types or submits anything: it reads the sample page the user
gave and checks every recorded step against it. A changed button label fails the run, the draft
stays unverified, and the save says so.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from workflow_record_plugin.session import TeachSession

PLUGIN_ROOT = Path(__file__).resolve().parents[1]

RECORDING = {
    "version": 1,
    "started_at": "2026-12-18T10:00:00+00:00",
    "url": "https://shop.example.test/orders",
    "steps": [
        {"t": 0.0, "type": "click", "selector": "input#order", "text": ""},
        {"t": 1.0, "type": "input", "selector": "input#order", "value": "A-1001"},
        {"t": 1.5, "type": "input", "selector": "form#lookup > input[name=\"pin\"]", "value": "{SECRET:password-1}"},
        {"t": 2.0, "type": "click", "selector": "form#lookup > button:nth-of-type(1)", "text": "Check status"},
        {"t": 2.4, "type": "navigate", "url": "https://shop.example.test/orders/A-1001"},
        {"t": 3.0, "type": "click", "selector": "a#print", "text": "Print"},
    ],
}

SAMPLE = """<!doctype html><title>Orders</title>
<h1>Order lookup</h1>
<form id="lookup" action="https://shop.example.test/submit" method="post">
  <label>Order <input id="order" name="order"></label>
  <input name="pin" type="password">
  <button type="submit">Check status</button>
</form>"""


def _session(home: Path) -> TeachSession:
    session = TeachSession(profile=lambda: ("home-a", "default"))
    session._target_dir = home / "recordings"
    session.id, session.state, session.rev, session.instance = "rec1", "preview", 5, "I1"
    session.tab = {"id": "t1", "title": "Orders", "url": RECORDING["url"]}
    session.preview = json.loads(json.dumps(RECORDING))
    return session


def _by_index(result):
    return {step["index"]: step for step in result["steps"]}


def test_matching_sample_verifies_without_submitting_anything(hermes_home):
    session = _session(hermes_home)
    result = session.sample("rec1", sample=SAMPLE, expect="Order lookup")
    steps = _by_index(result)
    assert result["verified"] is True and result["check"]["passed"] is True
    assert steps[0]["outcome"] == "simulated" and steps[1]["outcome"] == "simulated"
    # The secret is never typed, and the submit button is never pressed: both are simulated only.
    assert steps[2]["outcome"] == "simulated" and "vault" in steps[2]["reason"]
    assert steps[3]["outcome"] == "simulated" and "not submitted" in steps[3]["reason"]
    # Later pages are not in the sample: skipped, named, never loaded.
    assert steps[4]["outcome"] == "skipped" and steps[5]["outcome"] == "skipped"
    assert result["counts"] == {"simulated": 4, "skipped": 2, "failed": 0}
    path = Path(session.save("rec1", slug="orders")["path"])
    assert json.loads(path.read_text())["sample_check"]["verified"] is True


def test_a_changed_form_label_breaks_the_sample_and_the_draft_stays_unverified(hermes_home):
    session = _session(hermes_home)
    changed = SAMPLE.replace("Check status", "Track order")
    result = session.sample("rec1", sample=changed, expect="Order lookup")
    step = _by_index(result)[3]
    assert result["verified"] is False
    assert step["outcome"] == "failed" and "Check status" in step["reason"] and "Track order" in step["reason"]
    saved = json.loads(Path(session.save("rec1", slug="orders")["path"]).read_text())
    assert saved["sample_check"] == {"verified": False, "simulated": 3, "skipped": 2, "failed": 1, "check_passed": True}


def test_the_users_check_decides_and_a_verdict_does_not_survive_new_hide_choices(hermes_home):
    session = _session(hermes_home)
    result = session.sample("rec1", sample=SAMPLE, expect="Delivered")
    assert result["verified"] is False and result["check"]["passed"] is False
    assert session.sample("rec1", sample=SAMPLE, expect="")["verified"] is False  # no check, no trust
    assert session.sample("rec1", sample=SAMPLE, expect="Order lookup")["verified"] is True
    # Saved with other Hide choices than the ones tried: the file is not the one that passed.
    saved = json.loads(Path(session.save("rec1", slug="orders", hide=["3.text"])["path"]).read_text())
    assert saved["sample_check"]["verified"] is False


def test_sample_route_runs_on_the_preview_and_writes_nothing(hermes_home):
    spec = importlib.util.spec_from_file_location("wr_plugin_api_sample", PLUGIN_ROOT / "dashboard" / "plugin_api.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    _cdp, session_mod = module._plugin()
    session = _session(hermes_home)
    module_session = session_mod.SESSION
    session_mod.SESSION = session
    try:
        app = FastAPI()
        app.include_router(module.router, prefix="/p")
        res = TestClient(app).post("/p/sample", json={"recording": "rec1", "sample": SAMPLE, "expect": "Order lookup"})
        assert res.status_code == 200 and res.json()["verified"] is True
        stale = TestClient(app).post("/p/sample", json={"recording": "old", "sample": SAMPLE, "expect": "x"})
        assert stale.status_code == 409 and stale.json()["detail"]["code"] == "stale"
        assert session.status()["preview"]["sample"]["verified"] is True
        assert not (hermes_home / "recordings").exists()
    finally:
        session_mod.SESSION = module_session


# The real desktop/plugin.js under node (the review screen's hook harness from
# test_teach_review_matches_saved.py), every request answered by the real Python session.
DRIVER = r"""
import importlib.util, json, sys
from pathlib import Path
root, test_file, home, path = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), sys.argv[4]
body = json.loads(sys.argv[5] or "{}")
spec = importlib.util.spec_from_file_location("workflow_record_plugin", root / "__init__.py",
                                              submodule_search_locations=[str(root)])
pkg = importlib.util.module_from_spec(spec); sys.modules["workflow_record_plugin"] = pkg; spec.loader.exec_module(pkg)
spec = importlib.util.spec_from_file_location("wr_sample_test", test_file)
mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
s = mod._session(home)
args = (body.get("recording", ""), body.get("slug", ""), body.get("redact", []), body.get("hide", []))
if path == "/status":
    out = s.status()
elif path == "/sample":
    out = s.sample(*args, body.get("sample", ""), body.get("expect", ""))
else:
    out = {"/review": s.review, "/save": s.save}[path](*args)
print(json.dumps(out))
"""

SCREEN = r"""
const settleAll = async () => { await settle() }
const byAttr = a => find(n => n.props && a in n.props)
const press = label => find(n => n.type === 'Button' && text(n) === label)[0].props.onClick()
const shot = () => ({
  sample: byAttr('data-teach-sample')[0]?.props['data-teach-sample'],
  verified: byAttr('data-teach-sample')[0]?.props['data-teach-verified'],
  rows: byAttr('data-teach-sample-step').map(n => [n.props['data-teach-sample-step'], text(n)]),
  check: byAttr('data-teach-sample-check')[0]?.props['data-teach-sample-check'] ?? null,
  stale: byAttr('data-teach-sample-stale').length
})
const fill = (attr, value) => byAttr(attr)[0].props.onChange({ target: { value } })
await settleAll()
const out = { before: shot() }
fill('data-teach-sample-page', process.env.WR_CHANGED)
fill('data-teach-sample-expect', 'Order lookup')
await settleAll()
press('sampleRun'); await settleAll()
out.changed = shot()
fill('data-teach-sample-page', process.env.WR_SAMPLE)
await settleAll()
press('sampleRun'); await settleAll()
out.matching = shot()
// Tick Hide on the first typed value: the verdict no longer covers what Save would write.
const box = []; walk(find(n => n.type === 'div' && kids(n).some(c => c.type === 'code' && 'data-teach-value' in c.props))[0], n => n.type === 'input' && n.props.type === 'checkbox' && box.push(n))
box[0].props.onChange(); await settleAll()
out.afterHide = shot()
out.paths = requests.map(r => r.path)
console.log(JSON.stringify(out))
"""

NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_review_screen_tries_the_draft_on_a_sample_and_shows_each_outcome(tmp_path):
    spec = importlib.util.spec_from_file_location("wr_review_harness", Path(__file__).with_name("test_teach_review_matches_saved.py"))
    review = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(review)
    prefix = review.HARNESS.split("\nawait settle()\nconst out")[0]
    assert "['/status', '/review', '/save']" in prefix
    harness = tmp_path / "harness.mjs"
    harness.write_text(prefix.replace("['/status', '/review', '/save']", "['/status', '/review', '/save', '/sample']")
                       + SCREEN, encoding="utf-8")
    driver = tmp_path / "driver.py"
    driver.write_text(DRIVER, encoding="utf-8")
    home = tmp_path / "home"
    home.mkdir()
    env = {"PATH": "/usr/bin:/bin", "WR_SAMPLE": SAMPLE, "WR_CHANGED": SAMPLE.replace("Check status", "Track order")}
    run = subprocess.run([NODE, str(harness), (PLUGIN_ROOT / "desktop" / "plugin.js").as_uri(), sys.executable,
                          str(driver), str(PLUGIN_ROOT), __file__, str(home)],
                         check=False, capture_output=True, text=True, encoding="utf-8", timeout=120, env=env)
    assert run.returncode == 0, run.stderr[-4000:]
    out = json.loads(run.stdout)
    assert out["before"]["sample"] == "untried" and out["before"]["verified"] == "false"
    changed = out["changed"]
    assert changed["verified"] == "false" and changed["check"] == "passed"
    assert [o for o, _ in changed["rows"]] == ["simulated", "simulated", "simulated", "failed", "skipped", "skipped"]
    assert "why_label_changed" in changed["rows"][3][1] and "outcome_failed" in changed["rows"][3][1]
    assert out["matching"]["verified"] == "true" and out["matching"]["sample"] == "tried"
    # Hide changed after the try: back to unverified, the old rows no longer shown as the verdict.
    assert out["afterHide"]["sample"] == "stale" and out["afterHide"]["verified"] == "false"
    # Read-only: nothing was saved, and the only actions were reviews and sample tries.
    assert "/save" not in out["paths"] and out["paths"].count("/sample") == 2
    assert not (home / "recordings").exists()
