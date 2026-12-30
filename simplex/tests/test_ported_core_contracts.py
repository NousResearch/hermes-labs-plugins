"""Contracts hermes-agent's shared suites pinned for the bundled SimpleX adapter, ported with it."""

import asyncio
import json
import os
import re
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock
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


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in for ImageMagick is a shebang script")
def test_the_image_tool_never_sees_hermes_credentials(tmp_path, monkeypatch):
    from simplex_plugin.adapter import SimplexAdapter

    secrets = ("TELEGRAM_BOT_TOKEN", "GATEWAY_RELAY_SECRET", "OPENAI_API_KEY")
    for name in secrets:
        monkeypatch.setenv(name, f"fake-{name.lower()}")
    # The user's HOME stays although Hermes keeps its own children's under the profile.
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("TERMINAL_HOME_MODE", "profile")
    monkeypatch.setitem(sys.modules, "PIL", None)  # the fallback of an install without Pillow
    log, tool = tmp_path / "seen.jsonl", tmp_path / "tools" / "convert"
    tool.parent.mkdir()
    tool.write_text(
        f"#!{sys.executable}\nimport json, os, sys\n"
        f"open({str(log)!r}, 'a').write(json.dumps({{n: os.environ.get(n) for n in {[*secrets, 'HOME']!r}}}) + '\\n')\n"
        "open(sys.argv[-1], 'w').write('image')\n", encoding="utf-8")
    tool.chmod(0o755)
    monkeypatch.setenv("PATH", str(tool.parent))
    image = tmp_path / "picture.webp"
    image.write_bytes(b"image")

    sent, thumbnail = SimplexAdapter._prepare_image(str(image))
    assert (sent, bool(thumbnail)) == (str(image.with_suffix(".png")), True)
    seen = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert seen == [{**dict.fromkeys(secrets), "HOME": str(tmp_path)}] * 2


@pytest.mark.parametrize("suffix", ["png", "webp"])
def test_an_image_goes_out_as_given_without_a_tool_environment(tmp_path, monkeypatch, suffix):
    from gateway.config import PlatformConfig
    from simplex_plugin.adapter import SimplexAdapter

    adapter = SimplexAdapter(PlatformConfig(enabled=True, extra={"ws_url": "ws://127.0.0.1:9"}))
    adapter._send_items = AsyncMock(return_value="sent")
    monkeypatch.setitem(sys.modules, "PIL", None)
    started = []
    monkeypatch.setattr(subprocess, "run", lambda argv, **_kw: started.append(argv))
    monkeypatch.setenv("HERMES_CONFIG_BACKEND", "missing")  # its error is a SystemExit
    image = tmp_path / f"picture.{suffix}"
    image.write_bytes(b"image")
    assert asyncio.run(adapter.send_image_file("contact-42", str(image))) == "sent"
    [item] = adapter._send_items.await_args.args[1]
    assert (item["filePath"], item["msgContent"]["image"], started) == (str(image), "", [])
