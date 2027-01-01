"""A ``hermes auth add copilot`` login is one pool row holding the GitHub grant. The exchanged IDE token
lives about 30 minutes: it must never be saved over the grant, and its expiry must be recoverable with no
token in the environment."""

from __future__ import annotations

import pytest

import providers as _providers
from agent.credential_pool import AUTH_TYPE_API_KEY, PooledCredential, load_pool
from hermes_cli.auth import read_credential_pool

_providers.get_provider_profile("copilot")  # imports the copilot plugin package (credentials module)
from github_copilot_plugin.copilot import credentials

GRANT = "ghu_device_login_grant"

needs_core_seam = pytest.mark.skipif(
    "derived_api_key" not in PooledCredential.__dataclass_fields__,
    reason="core keeps the runtime key in access_token (no PooledCredential.derived_api_key)")


@pytest.fixture
def exchanges(monkeypatch):
    """Each exchange mints the next IDE token; records the grant it was asked with."""
    asked: list[str] = []

    def exchange(raw_token, **_kwargs):
        asked.append(raw_token)
        return f"tid=ide{len(asked)};exp=1", 9_999_999_999.0, None

    monkeypatch.setattr(credentials, "exchange_copilot_token", exchange)
    return asked


def _dispatched_row():
    load_pool("copilot").add_entry(PooledCredential(
        provider="copilot", id="pool87", label="github-device-1", auth_type=AUTH_TYPE_API_KEY, priority=0,
        source="manual:device_code", access_token=GRANT, base_url="https://api.githubcopilot.com"))
    pool = load_pool("copilot")
    entry = pool.select()
    profile = _providers.get_provider_profile("copilot")
    assert profile.prepare_pool_entry(entry, entry.runtime_api_key) == "tid=ide1;exp=1"
    return profile, pool, entry


@needs_core_seam
def test_exchanged_token_is_not_saved_over_the_grant(exchanges):
    _profile, pool, entry = _dispatched_row()

    assert entry.access_token == GRANT
    pool.mark_exhausted_and_rotate(status_code=429, credential_id=entry.id)

    (row,) = read_credential_pool("copilot")
    assert row["access_token"] == GRANT
    assert "tid=ide1" not in str(row)


@needs_core_seam
def test_renew_pool_key_exchanges_the_rows_grant_again(exchanges):
    profile, _pool, entry = _dispatched_row()

    assert profile.renew_pool_key(entry) == "tid=ide2;exp=1"
    assert exchanges == [GRANT, GRANT]
    assert entry.access_token == GRANT


@pytest.mark.parametrize("reason", ["unauthorized", "stale", "auxiliary_unauthorized"])
def test_runtime_refresh_finds_the_pool_login(exchanges, reason):
    profile, _pool, _entry = _dispatched_row()

    refreshed = profile.refresh_runtime_credentials(reason=reason)

    assert refreshed is not None and refreshed[0].startswith("tid=ide")
    assert set(exchanges) == {GRANT}


@needs_core_seam
def test_runtime_refresh_reads_a_pool_login_that_is_cooling_down(exchanges):
    profile, pool, entry = _dispatched_row()
    pool.mark_exhausted_and_rotate(status_code=401, credential_id=entry.id)

    refreshed = profile.refresh_runtime_credentials(reason="unauthorized")

    assert refreshed is not None and refreshed[0] == "tid=ide2;exp=1"


def test_renew_pool_key_uses_the_env_token_for_an_env_row(exchanges, monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setenv("GH_TOKEN", "gho_from_env")
    profile = _providers.get_provider_profile("copilot")
    row = SimpleNamespace(source="env:GH_TOKEN", access_token="tid=old;exp=1", base_url=None)

    assert profile.renew_pool_key(row) == "tid=ide1;exp=1"
    assert exchanges == ["gho_from_env"]
