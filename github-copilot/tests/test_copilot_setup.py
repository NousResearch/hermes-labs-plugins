"""Copilot's in-app device-code login hooks (``plugins/model-providers/copilot/setup.py``) against a
local fake of GitHub's device endpoints: the codes, the RFC 8628 poll answers and where the token lands."""

from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs

import pytest

import providers


class _FakeGitHub(BaseHTTPRequestHandler):
    replies: list[dict] = []
    seen: list[dict] = []

    def log_message(self, *args):
        pass

    def do_POST(self):
        fields = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        type(self).seen.append({"path": self.path, **{k: v[0] for k, v in fields.items()}})
        body = json.dumps(type(self).replies.pop(0)).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def github(monkeypatch, tmp_path):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    for var in ("COPILOT_GITHUB_TOKEN", "GH_TOKEN", "GITHUB_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    server = HTTPServer(("127.0.0.1", 0), _FakeGitHub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    _FakeGitHub.replies, _FakeGitHub.seen = [], []
    profile = providers.get_provider_profile("copilot")
    setup = sys.modules[f"{type(profile).__module__}.setup"]
    monkeypatch.setattr(setup, "_DEVICE_LOGIN_BASE", f"http://127.0.0.1:{server.server_port}")
    yield profile, _FakeGitHub
    server.shutdown()


def test_start_and_poll_follow_the_terminal_flow(github):
    profile, fake = github
    fake.replies = [
        {"device_code": "dev-1", "user_code": "ABCD-1234", "verification_uri": "https://github.com/login/device",
         "expires_in": 900, "interval": 5},
        {"error": "authorization_pending"},
        {"error": "slow_down", "interval": 12},
        {"error": "slow_down"},
        {"access_token": "gho_fake"},
    ]
    login = profile.start_device_login()
    assert {k: login[k] for k in ("user_code", "verification_url", "expires_in", "interval")} == {
        "user_code": "ABCD-1234", "verification_url": "https://github.com/login/device",
        "expires_in": 900, "interval": 8}   # GitHub's interval + the terminal flow's 3 s safety margin
    state = login["state"]
    assert profile.poll_device_login(state) == {"status": "pending"}
    slowed = profile.poll_device_login(state)
    assert (slowed["status"], slowed["interval"]) == ("pending", 15)   # server-supplied interval honoured
    state = slowed["state"]
    assert profile.poll_device_login(state)["interval"] == 20          # +5 s without one (RFC 8628)
    assert profile.poll_device_login(state) == {"status": "approved", "credential": "gho_fake"}
    assert [s["path"] for s in fake.seen] == ["/login/device/code"] + ["/login/oauth/access_token"] * 4
    assert {s["device_code"] for s in fake.seen[1:]} == {"dev-1"}


@pytest.mark.parametrize(("error", "status"), [("expired_token", "expired"), ("access_denied", "denied"),
                                               ("unsupported_grant_type", "error")])
def test_terminal_poll_errors_end_the_login(github, error, status):
    profile, fake = github
    fake.replies = [{"error": error}]
    assert profile.poll_device_login({"device_code": "dev-1", "interval": 5})["status"] == status


def test_saved_token_is_what_the_card_reports(github, tmp_path):
    profile, _fake = github
    assert profile.account_status()["logged_in"] is False
    profile.save_device_login("gho_saved")
    assert "COPILOT_GITHUB_TOKEN=gho_saved" in (tmp_path / ".env").read_text()
    status = profile.account_status()
    assert (status["logged_in"], status["source"], status["source_label"]) == (True, "env_var", "COPILOT_GITHUB_TOKEN")


def _add_copilot_pool_row(token: str, *, label: str = "github-device-1", entry_id: str = "pool87"):
    from agent.credential_pool import AUTH_TYPE_API_KEY, PooledCredential, load_pool

    load_pool("copilot").add_entry(PooledCredential(
        provider="copilot", id=entry_id, label=label, auth_type=AUTH_TYPE_API_KEY, priority=0,
        source="manual:device_code", access_token=token, base_url="https://api.githubcopilot.com"))


def test_account_status_reports_pool_only_login(github, monkeypatch):
    profile, _fake = github
    credentials = sys.modules[f"{type(profile).__module__}.credentials"]

    monkeypatch.setattr(credentials, "get_copilot_api_token", lambda raw: (_ for _ in ()).throw(AssertionError("no network")))
    _add_copilot_pool_row("ghu_pooled_token", label="work-copilot")

    status = profile.account_status()
    assert status["logged_in"] is True
    assert status["source"] == "credential_pool"
    assert status["source_label"] == "Credential pool (work-copilot)"
    assert status["token_preview"] is None
    assert status["has_refresh_token"] is False


def test_account_status_pool_only_without_label(github):
    profile, _fake = github
    _add_copilot_pool_row("ghu_pooled_token", label="")

    status = profile.account_status()
    assert (status["logged_in"], status["source"], status["source_label"]) == (True, "credential_pool", "Credential pool")


def test_account_status_prefers_env_over_pool(github):
    profile, _fake = github
    _add_copilot_pool_row("ghu_pooled_token", label="work-copilot")
    profile.save_device_login("gho_env_wins")

    status = profile.account_status()
    assert (status["logged_in"], status["source"], status["source_label"]) == (True, "env_var", "COPILOT_GITHUB_TOKEN")


def test_copilot_api_key_falls_back_to_pool_only_login(github, monkeypatch):
    profile, _fake = github
    credentials = sys.modules[f"{type(profile).__module__}.credentials"]
    setup = sys.modules[f"{type(profile).__module__}.setup"]

    _add_copilot_pool_row("ghu_pooled_token", label="github-device-1")
    seen = []
    monkeypatch.setattr(
        credentials, "get_copilot_api_token",
        lambda raw: (seen.append(raw), ("tid=exchanged_pool", None))[1],
    )

    api_key, source = setup.copilot_api_key()
    assert api_key == "tid=exchanged_pool"
    assert source == "credential_pool:copilot"
    assert seen == ["ghu_pooled_token"]


def test_copilot_api_key_keeps_already_exchanged_pool_token(github, monkeypatch):
    profile, _fake = github
    credentials = sys.modules[f"{type(profile).__module__}.credentials"]
    setup = sys.modules[f"{type(profile).__module__}.setup"]

    _add_copilot_pool_row("tid=already_exchanged;exp=9999999999", label="github-device-1")
    monkeypatch.setattr(credentials, "get_copilot_api_token", lambda raw: (_ for _ in ()).throw(AssertionError("should not re-exchange")))

    api_key, source = setup.copilot_api_key()
    assert api_key == "tid=already_exchanged;exp=9999999999"
    assert source == "credential_pool:copilot"


def test_copilot_api_key_ignores_classic_pat_env_and_uses_pool(github, monkeypatch):
    profile, _fake = github
    credentials = sys.modules[f"{type(profile).__module__}.credentials"]
    setup = sys.modules[f"{type(profile).__module__}.setup"]

    monkeypatch.setenv("GITHUB_TOKEN", "ghp_classic_pat_unsupported")
    _add_copilot_pool_row("ghu_pooled_token", label="github-device-1")
    monkeypatch.setattr(credentials, "get_copilot_api_token", lambda raw: ("tid=from_pool", None))

    api_key, source = setup.copilot_api_key()
    assert api_key == "tid=from_pool"
    assert source == "credential_pool:copilot"
