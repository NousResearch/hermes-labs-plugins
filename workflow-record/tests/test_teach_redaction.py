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
    s.id = "R1"
    s.state = "preview"
    s.tab = {"id": "T1", "title": tab_title, "url": "https://bank.example.test/home?user=ann"}
    s.started_at = "2026-12-16T00:00:00+00:00"
    s.preview = build_recording(s.tab["url"], s.started_at, [dict(e) for e in EVENTS])
    s._target_dir = home / "recordings"
    return s


def test_hiding_a_typed_value_scrubs_it_from_later_urls_selectors_and_labels(hermes_home):
    s = _session(hermes_home)
    index = next(st["index"] for st in s.status()["preview"]["steps"] if st["type"] == "input")
    saved = s.save("R1", "bank", redact=[index])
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
    saved = s.save("R1", preview["name"], hide=["url", "name", "3.url", "1.selector", "1.text"])
    path = Path(saved["path"])
    text = path.read_text(encoding="utf-8")
    for leaked in ("user=ann", "tok-9911", "ann-example", "/accounts/acct-77310\"]", "Open acct"):
        assert leaked not in text and leaked not in path.name, leaked
    assert path.name.startswith("recording-")


def test_credentials_in_navigation_urls_never_reach_the_file(hermes_home):
    """A password field in a GET form, or a login redirect, carries the secret in the NEXT URL,
    where the field masking never looks: the saved recording must not hold it either way."""
    events = [
        {"t": 1000.0, "type": "input", "selector": "input#pw", "name": "pw", "inputType": "password",
         "value": "{SECRET:pw}"},
        {"t": 2000.0, "type": "navigate", "url": "https://shop.example.test/login?user=ann&pw=hunter2-secret"},
        {"t": 3000.0, "type": "navigate",
         "url": "https://shop.example.test/cb?code=oauth-code-551&state=s1#access_token=at-77&scope=x"},
        {"t": 4000.0, "type": "navigate", "url": "https://bob:bobpass-1@shop.example.test/#/reset?token=rt-42"},
        {"t": 5000.0, "type": "navigate", "url": "https://shop.example.test/find?zip_code=94110&q=lamps"},
    ]
    s = _session(hermes_home)
    s.preview = build_recording("https://shop.example.test/start?api_key=k-123", s.started_at, events)
    preview_text = json.dumps(s.status()["preview"])
    text = Path(s.save("R1", "shop")["path"]).read_text(encoding="utf-8")
    for leaked in ("hunter2-secret", "oauth-code-551", "at-77", "bobpass-1", "rt-42", "k-123"):
        assert leaked not in text and leaked not in preview_text, leaked
    # Ordinary parameters (and the user name) stay so the task can still be replayed.
    for kept in ("user=ann", "state=s1", "zip_code=94110", "q=lamps", "bob:", "#/reset?token="):
        assert kept in text, kept


def test_hidden_value_placeholder_does_not_carry_a_hidden_selector(hermes_home):
    s = _session(hermes_home)
    s.preview = build_recording("https://x.example.test/", s.started_at, [
        {"t": 1000.0, "type": "input", "selector": "form > input#ann-example-mail", "value": "ann@mail.test"}])
    text = Path(s.save("R1", "x", redact=[0], hide=["0.selector"])["path"]).read_text(encoding="utf-8")
    assert "ann-example-mail" not in text and "ann@mail.test" not in text


def test_contenteditable_click_keeps_no_typed_text():
    from workflow_record_plugin.recording import normalize_event
    step = normalize_event({"t": 1, "type": "click", "selector": "div.editor", "tag": "div",
                            "editable": True, "text": "Dear Dr. Ortiz, my diagnosis is"})
    assert "text" not in step


def test_hiding_an_email_also_clears_its_css_escaped_copies_in_selectors(hermes_home):
    """The recorder writes ids through ``CSS.escape`` and attribute values through ``cssAttr``,
    so an email in a button id is saved as ``alice\\.w\\@example\\.com``; hiding the typed
    email must clear those spellings too (a leading digit becomes ``\\31 ``)."""
    email = "alice.w@example.com"
    events = [
        {"t": 1000.0, "type": "input", "selector": "input#email", "value": email},
        {"t": 2000.0, "type": "click", "selector": "button#send-alice\\.w\\@example\\.com", "text": "Go"},
        {"t": 3000.0, "type": "click", "selector": 'a[data-testid="to:alice.w\\@example.com"]', "text": "Go"},
        {"t": 4000.0, "type": "input", "selector": "input#\\31 23-acct", "value": "123-acct"},
    ]
    s = _session(hermes_home)
    s.preview = build_recording("https://x.test/", s.started_at, events)
    text = Path(s.save("R1", "x", redact=[0, 3])["path"]).read_text(encoding="utf-8")
    assert "alice" not in text and "example" not in text, text
    assert "23-acct" not in text, text
    doc = json.loads(text)
    assert doc["steps"][1]["selector"] == "button#send-{SECRET:hidden-1:value}"
