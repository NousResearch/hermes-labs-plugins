"""GHE hosts whose token exchange fails (e.g. GHEC *.ghe.com answering 404) must fall back to
the raw token against copilot-api.<hostname> instead of silently defaulting to the public
api.githubcopilot.com, which rejects an enterprise-scoped token (see #39, #101)."""

import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import copilot.credentials as cc


def test_non_ghe_exchange_success_is_unaffected():
    with patch.object(cc, "exchange_copilot_token",
                       return_value=("jwt-a", 0, "https://api.githubcopilot.com")):
        with patch.object(cc, "get_secret", return_value=""):
            token, base_url = cc.get_copilot_api_token("raw-a")
    assert (token, base_url) == ("jwt-a", "https://api.githubcopilot.com")


def test_non_ghe_exchange_failure_is_unaffected():
    with patch.object(cc, "exchange_copilot_token", side_effect=Exception("network error")):
        with patch.object(cc, "get_secret", return_value=""):
            token, base_url = cc.get_copilot_api_token("raw-b")
    assert (token, base_url) == ("raw-b", None)


def test_ghe_host_exchange_failure_routes_raw_token_to_copilot_api_host():
    with patch.object(cc, "exchange_copilot_token", side_effect=Exception("404 Not Found")):
        with patch.object(cc, "get_secret", return_value="trumpf.ghe.com"):
            token, base_url = cc.get_copilot_api_token("gho_realtoken")
    assert (token, base_url) == ("gho_realtoken", "https://copilot-api.trumpf.ghe.com")


def test_ghe_host_with_working_exchange_still_prefers_exchange_result():
    with patch.object(cc, "exchange_copilot_token",
                       return_value=("jwt-c", 0, "https://api.trumpf.ghe.com")):
        with patch.object(cc, "get_secret", return_value="trumpf.ghe.com"):
            token, base_url = cc.get_copilot_api_token("gho_anothertoken")
    assert (token, base_url) == ("jwt-c", "https://api.trumpf.ghe.com")


def test_ghe_hostname_strips_scheme_and_ignores_github_com():
    with patch.object(cc, "get_secret", return_value="https://trumpf.ghe.com/"):
        assert cc._ghe_hostname() == "trumpf.ghe.com"
    with patch.object(cc, "get_secret", return_value="github.com"):
        assert cc._ghe_hostname() is None
    with patch.object(cc, "get_secret", return_value=""):
        assert cc._ghe_hostname() is None
