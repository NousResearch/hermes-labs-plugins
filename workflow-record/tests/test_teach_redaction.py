"""Hiding in the Teach preview: what the user hides must be gone from EVERY saved field.

Offline: drives ``TeachSession`` from a synthetic preview (no browser). The account value a
user hides in a form field usually comes back later in the same task, in the URL the site
navigates to, in a link's selector or in a button label; hiding it must scrub all of those,
and the preview must show every field the file will hold so the user can hide the rest.
"""

from __future__ import annotations

import json
from pathlib import Path

from workflow_record_plugin.recording import build_recording
from workflow_record_plugin.session import TeachSession

ACCOUNT = "acct-77310"
EVENTS = [
    {"t": 1000.0, "type": "input", "selector": "form > input#account", "value": ACCOUNT},
    {"t": 2000.0, "type": "click", "selector": f'a[href="/accounts/{ACCOUNT}"]', "text": f"Open {ACCOUNT}"},
    {"t": 3000.0, "type": "navigate", "url": f"https://bank.example.test/accounts/{ACCOUNT}?q=acct%2D77310"},
    {"t": 4000.0, "type": "navigate", "url": "https://bank.example.test/statements?token=tok-9911"},
]


def _session(home: Path, tab_title: str = "Bank - Ann Example") -> TeachSession:
    s = TeachSession()
    s.state = "preview"
    s.tab = {"id": "T1", "title": tab_title, "url": "https://bank.example.test/home?user=ann"}
    s.started_at = "2026-12-16T00:00:00+00:00"
    s.preview = build_recording(s.tab["url"], s.started_at, [dict(e) for e in EVENTS])
    s._target_dir = home / "recordings"
    return s


def test_hiding_a_typed_value_scrubs_it_from_later_urls_selectors_and_labels(hermes_home):
    s = _session(hermes_home)
    index = next(st["index"] for st in s.status()["preview"]["steps"] if st["type"] == "input")
    saved = s.save("bank", redact=[index])
    text = Path(saved["path"]).read_text(encoding="utf-8")
    assert ACCOUNT not in text and "acct%2D77310" not in text
    doc = json.loads(text)
    assert doc["steps"][2]["url"].startswith("https://bank.example.test/accounts/{SECRET:hidden-")


def test_preview_shows_every_saved_field_and_urls_names_can_be_hidden(hermes_home):
    s = _session(hermes_home)
    preview = s.status()["preview"]
    # Everything the file will hold is in the preview: start URL, time, file name, step timing.
    assert preview["url"] == "https://bank.example.test/home?user=ann"
    assert preview["started_at"] and preview["name"] == "bank-ann-example"
    assert all("t" in st for st in preview["steps"])
    saved = s.save(preview["name"], hide=["url", "name", "3.url", "1.selector", "1.text"])
    path = Path(saved["path"])
    text = path.read_text(encoding="utf-8")
    for leaked in ("user=ann", "tok-9911", "ann-example", "/accounts/acct-77310\"]", "Open acct"):
        assert leaked not in text and leaked not in path.name, leaked
    assert path.name.startswith("recording-")
