"""#44: the context window, not the prompt cap, is the model's context size."""

import providers as _providers

_providers.get_provider_profile("copilot")
from github_copilot_plugin.copilot import catalog as cat  # noqa: E402


def _catalog(limits):
    return [{"id": "gpt-5.5", "capabilities": {"limits": limits}}]


def _reset():
    cat._copilot_context_cache = {}
    cat._copilot_context_cache_time = 0.0
    cat._copilot_context_cache_key = None


def test_prefers_context_window_over_prompt_cap(monkeypatch):
    _reset()
    monkeypatch.setattr(cat, "fetch_github_model_catalog", lambda **k: _catalog(
        {"max_context_window_tokens": 400000, "max_prompt_tokens": 272000, "max_output_tokens": 128000}))
    assert cat.get_copilot_model_context("gpt-5.5") == 400000


def test_falls_back_to_prompt_cap(monkeypatch):
    _reset()
    monkeypatch.setattr(cat, "fetch_github_model_catalog", lambda **k: _catalog({"max_prompt_tokens": 272000}))
    assert cat.get_copilot_model_context("gpt-5.5") == 272000


def test_invalid_window_falls_back(monkeypatch):
    _reset()
    for bad in (0, -1, "400000", None):
        _reset()
        monkeypatch.setattr(cat, "fetch_github_model_catalog", lambda **k: _catalog(
            {"max_context_window_tokens": bad, "max_prompt_tokens": 272000}))
        assert cat.get_copilot_model_context("gpt-5.5") == 272000


def test_no_limits_yields_none(monkeypatch):
    _reset()
    monkeypatch.setattr(cat, "fetch_github_model_catalog", lambda **k: _catalog({}))
    assert cat.get_copilot_model_context("gpt-5.5") is None


def test_boolean_window_falls_back(monkeypatch):
    # bool is a subclass of int, so a bare isinstance check would accept True
    # as a context window of one token. Both fields must reject booleans.
    for bad in (True, False):
        _reset()
        monkeypatch.setattr(cat, "fetch_github_model_catalog", lambda **k: _catalog(
            {"max_context_window_tokens": bad, "max_prompt_tokens": 272000}))
        assert cat.get_copilot_model_context("gpt-5.5") == 272000


def test_boolean_prompt_cap_yields_none(monkeypatch):
    _reset()
    monkeypatch.setattr(cat, "fetch_github_model_catalog", lambda **k: _catalog(
        {"max_prompt_tokens": True}))
    assert cat.get_copilot_model_context("gpt-5.5") is None


def _tiered(default_cap, long_cap=1000000):
    """A catalog entry shaped like the live /models payload: a 1M window that only the
    long_context pricing tier unlocks, and a lower default-tier prompt cap."""
    return [{
        "id": "claude-opus-5.5",
        "billing": {"token_prices": {
            "default": {"max_prompt_tokens": default_cap},
            "long_context": {"max_prompt_tokens": long_cap},
        }},
        "capabilities": {"limits": {
            "max_context_window_tokens": 1000000, "max_prompt_tokens": 1000000, "max_output_tokens": 128000,
        }},
    }]


def test_prefers_default_tier_prompt_cap_over_window(monkeypatch):
    # Copilot rejects prompts above the default tier's cap ("Request exceeds the model's prompt
    # budget after reserving output (200330 tokens; limit 200000)") unless the session opts into
    # long_context, so compression must be sized against that cap, not the 1M window.
    _reset()
    monkeypatch.setattr(cat, "fetch_github_model_catalog", lambda **k: _tiered(200000))
    assert cat.get_copilot_model_context("claude-opus-5.5") == 200000


def test_invalid_default_tier_cap_falls_back_to_window(monkeypatch):
    for bad in (0, -1, "200000", None, True):
        _reset()
        monkeypatch.setattr(cat, "fetch_github_model_catalog", lambda **k: _tiered(bad))
        assert cat.get_copilot_model_context("claude-opus-5.5") == 1000000


def test_malformed_billing_falls_back_to_window(monkeypatch):
    for billing in ("x", [], {"token_prices": "x"}, {"token_prices": {"default": "x"}}):
        _reset()
        entry = _tiered(200000)
        entry[0]["billing"] = billing
        monkeypatch.setattr(cat, "fetch_github_model_catalog", lambda **k: entry)
        assert cat.get_copilot_model_context("claude-opus-5.5") == 1000000
