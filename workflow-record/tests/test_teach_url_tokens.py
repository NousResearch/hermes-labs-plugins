"""Credentials in URLs whose parameter values carry a ``?`` of their own, and URL-shaped tab titles.

Offline: synthetic previews driven through ``TeachSession`` and saved to a scratch home. A value
such as ``next=/docs?q=help`` holds a second ``?``; the credential before it must still be masked,
in the query and in a fragment route. A tab with no ``<title>`` reports its URL as the title, and
that URL (with its token) must never become the file name or reach the ``/learn`` line.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from workflow_record_plugin.recording import build_recording, mask_url
from workflow_record_plugin import session as session_mod
from workflow_record_plugin.session import TeachSession

CANARY = "codeCanary"


@pytest.mark.parametrize("url, kept", [
    ("https://ex.test/cb?code=codeCanary&next=/docs?q=help", ["next=/docs?q=help"]),
    ("https://ex.test/cb?next=/docs?q=help&code=codeCanary", ["next=/docs?q=help"]),
    ("https://ex.test/#/cb?code=codeCanary&next=/docs?q=help", ["#/cb?", "next=/docs?q=help"]),
    ("https://ex.test/#code=codeCanary&next=/docs?q=help", ["next=/docs?q=help"]),
    ("https://ex.test/#/cb?next=/docs?q=help&code=codeCanary", ["#/cb?", "next=/docs?q=help"]),
    ("https://ex.test/cb?next=/docs?code=codeCanary", ["next=/docs?code="]),
    ("https://ex.test/cb?next=%2Fdocs%3Fcode%3DcodeCanary%26q%3Dhelp", ["next=", "q%3Dhelp"]),
    ("https://ex.test/#/a?next=/b?token=codeCanary", ["#/a?next=/b?token="]),
])
def test_credential_before_or_inside_a_nested_question_mark_is_masked(url, kept):
    masked = mask_url(url)
    assert CANARY.lower() not in masked.lower(), masked
    for piece in kept:
        assert piece in masked, (piece, masked)


@pytest.mark.parametrize("url", [
    "https://ex.test/docs?q=help&page=2",
    "https://ex.test/#/route?next=/docs?q=help",
    "https://ex.test/a?b",
    "https://ex.test/?",
])
def test_ordinary_urls_stay_byte_for_byte(url):
    assert mask_url(url) == url


def _session(home: Path, title: str, url: str, events=()) -> TeachSession:
    s = TeachSession()
    s.id, s.state = "R1", "preview"
    s.tab = {"id": "T1", "title": title, "url": url}
    s.started_at = "2026-12-17T00:00:00+00:00"
    s.preview = build_recording(url, s.started_at, list(events) or [
        {"t": 1000.0, "type": "click", "selector": "button#go", "text": "Go"}])
    s._target_dir = home / "recordings"
    return s


URL_TITLES = [
    "https://app.example.test/cb?code=codeCanary&next=/docs?q=help",
    "app.example.test/cb?code=codeCanary",
    "https://app.example.test/#/cb?access_token=codeCanary",
    "http://ann:codeCanary@app.example.test/",
    "Redirecting https://app.example.test/cb?code=codeCanary",
]


@pytest.mark.parametrize("title", URL_TITLES)
def test_url_shaped_title_never_names_the_file_or_the_learn_line(hermes_home, title):
    s = _session(hermes_home, title, "https://app.example.test/cb?code=codeCanary")
    preview = s.status()["preview"]
    assert CANARY.lower() not in json.dumps(preview).lower()
    assert preview["name"] and "code" not in preview["name"]
    saved = s.save("R1", preview["name"])
    path = Path(saved["path"])
    for text in (path.name, saved["learn"], path.read_text(encoding="utf-8")):
        assert CANARY.lower() not in text.lower(), text
    assert "app-example-test" in path.name and path.name.endswith(".json"), path.name  # names the site


@pytest.mark.parametrize("title", URL_TITLES)
def test_raw_url_slug_from_an_older_client_is_not_trusted(hermes_home, title):
    s = _session(hermes_home, title, "https://app.example.test/cb?code=codeCanary")
    saved = s.save("R1", title)  # a client that sends the raw title as the slug
    assert CANARY.lower() not in saved["learn"].lower()
    assert CANARY.lower() not in Path(saved["path"]).name.lower()


@pytest.mark.parametrize("title", URL_TITLES)
def test_hiding_the_url_also_drops_a_url_shaped_name(hermes_home, title):
    s = _session(hermes_home, title, "https://app.example.test/cb?code=codeCanary")
    saved = s.save("R1", s.status()["preview"]["name"], hide=["url"])
    path = Path(saved["path"])
    assert path.name.startswith("recording-"), path.name
    for text in (path.name, saved["learn"], path.read_text(encoding="utf-8")):
        assert CANARY.lower() not in text.lower() and "app-example" not in text, text


def test_descriptive_titles_keep_their_name(hermes_home):
    for title, name in [("Bank - Ann Example", "bank-ann-example"), ("What is this?", "what-is-this"),
                        ("Q&A = help", "q-a-help"), ("Docs: v2.1 release", "docs-v2-1-release")]:
        assert session_mod.recording_name(title) == name
        s = _session(hermes_home, title, "https://bank.example.test/home")
        assert s.status()["preview"]["name"] == name
        saved = s.save("R1", name, hide=["url"])
        assert Path(saved["path"]).name.startswith(name + "-")
