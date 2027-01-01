"""Regression: Copilot /models catalog must honor COPILOT_API_BASE_URL / GHEC host.

On GHEC the public api.githubcopilot.com/models rejects the enterprise token (401) while
https://copilot-api.<enterprise>.ghe.com/models returns the account's catalog. The plugin
must prefer the configured/derived Copilot API base when fetching /models.
"""

from unittest.mock import patch

import providers as _providers

_providers.get_provider_profile("copilot")
from github_copilot_plugin.copilot import catalog
from github_copilot_plugin.copilot.activation import copilot_user_flow


_PAYLOAD = {"data": [{"id": "claude-sonnet-5.6", "capabilities": {"type": "chat"}}]}


def _only_ghec(url, *, timeout, headers):
    if url == "https://copilot-api.acme.ghe.com/models":
        return _PAYLOAD
    raise ValueError(f"unexpected url {url}")


def test_catalog_prefers_configured_copilot_api_base_url(monkeypatch):
    monkeypatch.setenv("COPILOT_API_BASE_URL", "https://copilot-api.acme.ghe.com")
    monkeypatch.delenv("COPILOT_GH_HOST", raising=False)
    with copilot_user_flow(), patch.object(catalog, "get_json", side_effect=_only_ghec) as fetch:
        assert catalog.copilot_picker_catalog() == ["claude-sonnet-5.6"]
    assert fetch.call_args_list[0].args == ("https://copilot-api.acme.ghe.com/models",)


def test_catalog_derives_ghec_base_from_gh_host(monkeypatch):
    monkeypatch.delenv("COPILOT_API_BASE_URL", raising=False)
    monkeypatch.setenv("COPILOT_GH_HOST", "acme.ghe.com")
    with copilot_user_flow(), patch.object(catalog, "get_json", side_effect=_only_ghec) as fetch:
        assert catalog.copilot_picker_catalog() == ["claude-sonnet-5.6"]
    assert fetch.call_args_list[0].args == ("https://copilot-api.acme.ghe.com/models",)


def test_catalog_falls_back_to_public_when_preferred_fails(monkeypatch):
    monkeypatch.setenv("COPILOT_API_BASE_URL", "https://copilot-api.acme.ghe.com")
    monkeypatch.delenv("COPILOT_GH_HOST", raising=False)

    def public_only(url, *, timeout, headers):
        if url == "https://api.githubcopilot.com/models":
            return _PAYLOAD
        raise ValueError("preferred down")

    with copilot_user_flow(), patch.object(catalog, "get_json", side_effect=public_only) as fetch:
        assert catalog.copilot_picker_catalog() == ["claude-sonnet-5.6"]
    urls = [c.args[0] for c in fetch.call_args_list]
    assert urls[0] == "https://copilot-api.acme.ghe.com/models"
    assert "https://api.githubcopilot.com/models" in urls


def test_probe_models_reports_resolved_ghec_base(monkeypatch):
    monkeypatch.setenv("COPILOT_API_BASE_URL", "https://copilot-api.acme.ghe.com")
    profile = _providers.get_provider_profile("copilot")
    with patch.object(catalog, "_fetch_github_models", return_value=["claude-sonnet-5.6"]):
        models, models_url, base_url = profile.probe_models(
            base_url="https://copilot-api.acme.ghe.com", api_key="tok"
        )
    assert models == ["claude-sonnet-5.6"]
    assert models_url == "https://copilot-api.acme.ghe.com/models"
    assert base_url == "https://copilot-api.acme.ghe.com"
