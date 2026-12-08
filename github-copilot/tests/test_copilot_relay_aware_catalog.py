"""A Copilot plan host in ``model.base_url`` lists the account's live catalog; a relay never gets it.

Driven through core's ``provider_model_ids``, the call behind the model picker and its refresh.
"""

from __future__ import annotations

import dataclasses
from unittest.mock import patch

import pytest

from github_copilot_plugin.copilot import catalog

_PAYLOAD = {"data": [{"id": "live-account-model", "capabilities": {"type": "chat"}}]}

needs_relay_aware_core = pytest.mark.skipif(
    not catalog._core_has_relay_aware_catalog(), reason="core lacks ProviderProfile.relay_aware_catalog")


def _list_copilot_models(home, base_url: str, provider: str = "copilot"):
    (home / "config.yaml").write_text(f"model:\n  provider: {provider}\n  default: gpt-5.4\n  base_url: {base_url}\n")
    from hermes_cli.models import provider_model_ids

    with patch.object(catalog, "_resolve_copilot_catalog_api_key_candidates", return_value=["tid_account"]), \
            patch.object(catalog, "get_json", return_value=_PAYLOAD) as fetch:
        models = provider_model_ids("copilot", force_refresh=True)
    return models, [c.args[0] for c in fetch.call_args_list]


def test_the_profile_opts_in_exactly_when_core_has_the_field():
    from providers import get_provider_profile
    from providers.base import ProviderProfile

    core_field = "relay_aware_catalog" in {f.name for f in dataclasses.fields(ProviderProfile)}
    assert getattr(get_provider_profile("copilot"), "relay_aware_catalog", False) is core_field


@needs_relay_aware_core
@pytest.mark.parametrize("plan_host", ["individual", "business", "enterprise"])
def test_a_plan_host_lists_the_live_account_catalog(hermes_home, plan_host):
    models, fetched = _list_copilot_models(hermes_home, f"https://api.{plan_host}.githubcopilot.com")

    assert models == ["live-account-model"]
    assert fetched == [catalog.COPILOT_MODELS_URL]


@needs_relay_aware_core
@pytest.mark.parametrize("relay", [
    "https://relay.example.com/v1", "https://api.githubcopilot.com.example", "https://[broken"])
def test_a_relay_serves_the_curated_list_without_calling_github(hermes_home, relay):
    models, fetched = _list_copilot_models(hermes_home, relay)

    assert fetched == []
    assert set(models) <= {*catalog.STATIC_MODELS, "gpt-5.4"}


def test_another_providers_base_url_does_not_stop_the_copilot_catalog(hermes_home):
    """``model.base_url`` belongs to the configured provider; Copilot's own listing still runs."""
    from github_copilot_plugin.copilot.activation import copilot_user_flow

    with copilot_user_flow():
        models, fetched = _list_copilot_models(hermes_home, "https://relay.example.com/v1", provider="openrouter")

    assert models == ["live-account-model"]
    assert fetched == [catalog.COPILOT_MODELS_URL]
