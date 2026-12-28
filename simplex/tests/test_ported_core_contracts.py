"""Contracts hermes-agent's shared suites pinned for the bundled SimpleX adapter, ported with it."""

import asyncio
import json
import os
import re
from types import SimpleNamespace
from urllib.parse import unquote

import pytest

pytest.importorskip("websockets")


def _send(monkeypatch, ws_url="ws://simplex.invalid:5225"):
    from simplex_plugin import adapter as sx

    return sx._standalone_send(SimpleNamespace(extra={"ws_url": ws_url}), "@alice", "hi")


PASSWORD = "qzxqzxqzx"


def _leaks(text):
    return PASSWORD in text or PASSWORD in unquote(text)


@pytest.mark.parametrize("shape", ["http://bob:{pw}@127.0.0.1:1", "http://127.0.0.1:1/{pw}", "socks5://bob:{pw}@127.0.0.1:1"])
def test_a_failed_send_never_carries_the_proxy_secret(monkeypatch, shape):
    for name in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "https_proxy", "http_proxy", "all_proxy"):
        monkeypatch.setenv(name, shape.format(pw=PASSWORD))
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    result = asyncio.run(asyncio.wait_for(_send(monkeypatch), 30))
    assert result.get("error") and not _leaks(json.dumps(result)), result


@pytest.mark.parametrize("no_proxy, ws_url", [
    ("localhost", "ws://localhost.:5225"),  # no library strips the trailing dot: this host is proxied
    ("bücher.example", "ws://bücher.example:5225"),  # NO_PROXY is compared raw, the host IDNA-encoded
    ("xn--bcher-kva.example", "ws://xn--bcher-kva.example:5225")])
def test_a_host_no_proxy_does_not_match_keeps_the_secret_redacted(monkeypatch, no_proxy, ws_url):
    for name in ("HTTPS_PROXY", "HTTP_PROXY"):
        monkeypatch.setenv(name, f"http://bob:{PASSWORD}@127.0.0.1:1/p")
    monkeypatch.setenv("NO_PROXY", no_proxy)
    error = asyncio.run(asyncio.wait_for(_send(monkeypatch, ws_url), 60))["error"]
    assert re.search(r"\b\w+ via ", error) and not _leaks(error), error


def test_env_enablement_reads_only_through_the_scoped_getter(monkeypatch):
    """A secondary profile is seeded only from its own scope, never from a raw env read."""
    import gateway.platforms._shared as shared
    from simplex_plugin import adapter as sx

    scope = {"SIMPLEX_WS_URL": "ws://x", "SIMPLEX_GROUP_ALLOWED": "g"}
    raw_hits = []
    monkeypatch.setattr(shared, "_scoped_get_secret", lambda name, default=None: scope.get(name, default))
    monkeypatch.setattr(os, "getenv", lambda key, default=None: raw_hits.append(key) or default)
    assert sx._env_enablement() == {"ws_url": "ws://x", "group_allowed": "g"}
    assert raw_hits == []
