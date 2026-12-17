"""Tokens in percent-encoded or ``key= value`` tab titles, and hidden texts written into selectors
with CSS escaping AND percent-encoding at once.

Offline: synthetic previews driven through ``TeachSession`` and saved to a scratch home; every
saved artifact (file name, /learn line, file bytes) is read back.
"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import quote

import pytest

from workflow_record_plugin.recording import build_recording
from workflow_record_plugin.session import TeachSession, recording_name, redact_recording

CANARY = "codeCanary"


def _session(home: Path, title: str, url: str = "https://app.example.test/") -> TeachSession:
    s = TeachSession()
    s.id, s.state = "R1", "preview"
    s.tab = {"id": "T1", "title": title, "url": url}
    s.started_at = "2026-12-17T00:00:00+00:00"
    s.preview = build_recording(url, s.started_at, [
        {"t": 1000.0, "type": "click", "selector": "button#go", "text": "Go"}])
    s._target_dir = home / "recordings"
    return s


LEAKY_TITLES = [
    quote("https://app.example.test/?code=codeCanary", safe=""),
    quote(quote("https://app.example.test/?code=codeCanary", safe=""), safe=""),
    "Redirect " + quote("https://app.example.test/cb?code=codeCanary", safe=""),
    "app.example.test%2F%3Fcode%3DcodeCanary",
    "Login code= codeCanary",
    "Login code=  codeCanary",
    "Login code = codeCanary",
    "Login access_token = codeCanary",
    "Login code =codeCanary",
    "Login code%3D codeCanary",
]


@pytest.mark.parametrize("title", LEAKY_TITLES)
def test_title_token_never_names_the_file_or_the_learn_line(hermes_home, title):
    s = _session(hermes_home, title)
    preview = s.status()["preview"]
    assert CANARY.lower() not in preview["name"].lower(), preview["name"]
    out = s.save("R1", preview["name"])
    path = Path(out["path"])
    assert path.is_file()
    for text in (path.name, out["learn"], path.read_text(encoding="utf-8")):
        assert CANARY.lower() not in text.lower(), text
    assert "3a-2f" not in path.name and "3d" not in path.name


@pytest.mark.parametrize("title, name", [
    ("Bank - Ann Example", "bank-ann-example"),
    ("== Bank ==", "bank"),
    ("Q&A = help", "q-a-help"),
    ("C++ guide 100% done", "c-guide-100-done"),
    (quote("https://app.example.test/?code=x", safe=""), "app-example-test"),
    ("Login code= codeCanary", "login"),
])
def test_descriptive_titles_keep_their_words(title, name):
    assert recording_name(title) == name


def _doc(selector: str, value: str = "ann@x.test"):
    return build_recording("https://x.test/", "t", [
        {"t": 1.0, "type": "input", "selector": "input#email", "value": value},
        {"t": 2.0, "type": "click", "selector": selector, "text": "Go"},
    ])


@pytest.mark.parametrize("selector", [
    r"button#ann\@x\.test",                 # CSS-escaped
    r"button#ann\%40x\.test",               # percent-encoded, its % CSS-escaped
    r"button#ann\25 40x\2e test",           # percent-encoded, % as a CSS hex escape
    r"button#ann\%2540x\.test",             # doubly percent-encoded
    r"button#ann\%\34 0x\.test",            # hex digit of the percent form CSS-escaped too
    r"a[href='/u/ann%40x.test']",           # plain percent-encoding
    r"button#ANN\40 X\2E TEST",             # CSS hex escapes, other case
    r"button#ann\40" "\tx.test",            # hex escape ended by a tab
])
def test_hidden_value_is_scrubbed_from_combined_css_and_percent_encoded_selectors(hermes_home, selector):
    rec, hidden = redact_recording(_doc(selector), [0])
    assert hidden == ["ann@x.test"]
    saved = json.dumps(rec)
    assert "{SECRET:hidden-1:value}" in rec["steps"][1]["selector"], rec["steps"][1]["selector"]
    assert "ann" not in saved.lower().replace("{secret:hidden-1:value}", ""), saved


def test_saved_file_holds_no_combined_escape_copy(hermes_home):
    s = _session(hermes_home, "Sign in")
    s.preview = _doc(r"button#ann\%40x\.test")
    out = s.save("R1", "sign-in", redact=[0])
    text = Path(out["path"]).read_text(encoding="utf-8")
    assert "ann" not in text.lower() and "40x" not in text, text


def test_unrelated_selectors_stay_byte_for_byte():
    rec, _ = redact_recording(_doc(r"button#annex\.test\%41"), [0])
    assert rec["steps"][1]["selector"] == r"button#annex\.test\%41"
