"""Credentials inside nested redirect targets, and URLs too malformed or deep to mask part by part.

Offline and synthetic. A redirect parameter (``?next=``) can carry a whole URL, percent-encoded
or not, whose own fragment (``#code=``, ``#access_token=``) or userinfo (``https://u:pw@host``)
holds the credential; the masking must reach it. A URL nested past the budget (``#`` followed by
1200 ``?``) must neither crash the recording nor be stored as it came: it fails closed.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

import pytest

from workflow_record_plugin import recording as recording_mod
from workflow_record_plugin.recording import build_recording, mask_url
from workflow_record_plugin.session import TeachSession

CANARY = "nestCanary"
BASE = "https://a.test/?next="


def _enc(text: str) -> str:
    return quote(text, safe="")


@pytest.mark.parametrize("inner", [
    "/x#code=nestCanary",
    "/x#access_token=nestCanary",
    "/x?foo=1#access_token=nestCanary",
    "/x?foo=1#/cb?code=nestCanary",
    "/x?a=1&next=/b?code=nestCanary",
    "https://u:nestCanary@b.test/x?x=1",
    "https://b.test/cb#id_token=nestCanary&state=s",
])
def test_percent_encoded_redirect_target_is_masked(inner):
    masked = mask_url(BASE + _enc(inner))
    assert CANARY not in masked, masked
    assert masked.startswith(BASE), masked


@pytest.mark.parametrize("url", [
    "https://a.test/?next=https://u:nestCanary@b.test/x",
    "https://a.test/#next=/x#code=nestCanary",
    "https://a.test/?next=" + _enc(_enc("/x#code=nestCanary")),
    "https://a.test/?next=" + _enc(_enc(_enc("/x#token=nestCanary"))),
    "https://a.test/?next=" + _enc("/x?next=" + _enc("https://b.test/#token=nestCanary")),
])
def test_raw_and_multiply_encoded_nesting_is_masked(url):
    assert CANARY not in mask_url(url)


def test_masked_userinfo_keeps_the_user_and_host():
    masked = mask_url("https://a.test/?next=https://ann:nestCanary@b.test/x")
    assert masked == "https://a.test/?next=https://ann:{SECRET:url-password}@b.test/x"


@pytest.mark.parametrize("url", [
    "https://a.test/?next=https://b.test/x?q=1#top",
    "https://a.test/?next=" + _enc("/docs?q=help#section-2"),
    "https://a.test/?next=" + _enc("https://b.test/x?q=1"),
    "https://a.test/?email=ann@b.test&pad=x==",
    "https://a.test/#/route?next=/docs?q=help",
    "https://a.test/?next=" + _enc("/a?next=" + _enc("/b?next=" + _enc("/c?q=1"))),
    "https://a.test/?next=/a?next=/b?next=/c?next=/d?next=/e?q=1",
])
def test_benign_nested_urls_stay_byte_for_byte(url):
    assert mask_url(url) == url


def test_a_thousand_question_marks_fail_closed_without_recursion_error():
    url = "https://x.test/#" + "?" * 1200 + "code=nestCanary"
    masked = mask_url(url)
    assert CANARY not in masked
    assert masked == "https://x.test/#{SECRET:url-fragment}"


def test_deep_query_nesting_fails_closed_and_drops_userinfo():
    url = "https://ann:pw@x.test/p?" + "?" * 1200 + "q=nestCanary#frag"
    masked = mask_url(url)
    assert CANARY not in masked and "pw" not in masked
    assert masked == "https://{SECRET:url-userinfo}@x.test/p?{SECRET:url-query}#{SECRET:url-fragment}"


def test_deep_encoding_chain_fails_closed():
    value = "/x#code=nestCanary"
    for _ in range(recording_mod._MAX_URL_DEPTH + 5):
        value = _enc(value)
    masked = mask_url("https://x.test/?next=" + value)
    assert CANARY not in masked
    assert masked == "https://x.test/?{SECRET:url-query}"


def test_unparseable_url_fails_closed_instead_of_passing_through():
    masked = mask_url("http://[::1/cb?code=nestCanary#access_token=nestCanary")
    assert CANARY not in masked
    assert masked == "http://[::1/cb?{SECRET:url-query}#{SECRET:url-fragment}"


def test_mask_url_never_raises_on_recursion_error(monkeypatch):
    def boom(*_a, **_k):
        raise RecursionError

    monkeypatch.setattr(recording_mod, "_mask_url", boom)
    assert mask_url("https://x.test/?code=nestCanary") == "https://x.test/?{SECRET:url-query}"


def test_saved_recording_has_no_nested_or_deep_credentials(hermes_home: Path):
    urls = [BASE + _enc("/x#code=nestCanary"),
            BASE + _enc("https://u:nestCanary@b.test/x"),
            "https://x.test/#" + "?" * 1200 + "code=nestCanary"]
    events = [{"t": 1000.0 + i, "type": "navigate", "url": u} for i, u in enumerate(urls)]
    events.append({"t": 2000.0, "type": "click", "selector": "button#go", "text": "Go"})
    s = TeachSession()
    s.id, s.state = "R1", "preview"
    s.tab = {"id": "T1", "title": "Example", "url": urls[-1]}
    s.started_at = "2026-12-17T00:00:00+00:00"
    s.preview = build_recording(urls[-1], s.started_at, events)
    s._target_dir = hermes_home / "recordings"
    saved = Path(s.save("R1", "demo")["path"])
    assert CANARY not in saved.read_text(encoding="utf-8")
