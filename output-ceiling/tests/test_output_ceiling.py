"""output-ceiling plugin tests: run through Hermes' real discovery and middleware chains."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from hermes_cli.middleware import apply_llm_request_middleware, run_llm_execution_middleware


def _chat_request(**extra):
    return {"model": "moonshotai/kimi-k3.1-pro", "messages": [{"role": "user", "content": "hi"}], **extra}


def _chat_response(text="ok", completion_tokens=None):
    usage = (
        SimpleNamespace(completion_tokens=completion_tokens, prompt_tokens=10, total_tokens=10 + completion_tokens)
        if completion_tokens is not None
        else None
    )
    message = SimpleNamespace(role="assistant", content=text, tool_calls=None)
    choice = SimpleNamespace(index=0, message=message, finish_reason="stop")
    return SimpleNamespace(id="resp-1", object="chat.completion", created=0, model="test", choices=[choice], usage=usage)


def _run_request(plugin, request, **context):
    defaults = {
        "model": request.get("model", ""),
        "provider": "openrouter",
        "base_url": "https://openrouter.ai/api/v1",
        "api_mode": "chat_completions",
    }
    defaults.update(context)
    return apply_llm_request_middleware(request, **defaults)


# --------------------------------------------------------------------------- request middleware


def test_default_ceiling_added_to_uncapped_chat_request(plugin):
    result = _run_request(plugin, _chat_request())
    assert result.payload["max_tokens"] == 16384
    assert result.changed is True
    assert result.trace == [{"source": "output-ceiling", "reason": "set max_tokens to 16384 tokens"}]


@pytest.mark.parametrize("plugin", [{"max_output_tokens": 4096}], indirect=True)
def test_configured_global_ceiling(plugin):
    result = _run_request(plugin, _chat_request())
    assert result.payload["max_tokens"] == 4096


@pytest.mark.parametrize(
    "plugin",
    [
        {"max_output_tokens": 8192, "provider_limits": {"openrouter": 2048}},
        {"max_output_tokens": 8192, "provider_limits": {"OpenRouter": 2048}},
    ],
    indirect=True,
)
def test_provider_limit_overrides_global_and_is_case_insensitive(plugin):
    result = _run_request(plugin, _chat_request(), provider="OpenRouter")
    assert result.payload["max_tokens"] == 2048


@pytest.mark.parametrize(
    "plugin",
    [
        {
            "max_output_tokens": 8192,
            "provider_limits": {"openrouter": 2048},
            "model_limits": {"moonshotai/kimi-k3.1-pro": 1024, "openrouter:moonshotai/kimi-k3.1-pro": 512},
        }
    ],
    indirect=True,
)
def test_scoped_model_limit_beats_model_limit_beats_provider_limit(plugin):
    result = _run_request(plugin, _chat_request())
    assert result.payload["max_tokens"] == 512

    other = _run_request(plugin, {**_chat_request(), "model": "other/model"}, model="other/model")
    assert other.payload["max_tokens"] == 2048


@pytest.mark.parametrize("plugin", [{"model_limits": {"moonshotai/kimi-k3.1-pro": 0}}], indirect=True)
def test_zero_model_limit_disables_plugin_for_that_model(plugin):
    result = _run_request(plugin, _chat_request())
    assert result.payload == _chat_request()
    assert result.changed is False
    assert result.trace == []


@pytest.mark.parametrize("plugin", [{"provider_limits": {"openrouter": 0}}], indirect=True)
def test_zero_provider_limit_disables_plugin_for_that_provider(plugin):
    result = _run_request(plugin, _chat_request())
    assert result.changed is False


@pytest.mark.parametrize("plugin", [{"max_output_tokens": 0}], indirect=True)
def test_zero_global_ceiling_disables_plugin(plugin):
    result = _run_request(plugin, _chat_request())
    assert result.changed is False


def test_existing_cap_is_left_alone_by_default(plugin):
    request = _chat_request(max_tokens=50000)
    result = _run_request(plugin, request)
    assert result.payload["max_tokens"] == 50000
    assert result.changed is False


def test_existing_lower_cap_is_never_raised(plugin):
    request = _chat_request(max_tokens=512)
    result = _run_request(plugin, request)
    assert result.payload["max_tokens"] == 512
    assert result.changed is False


@pytest.mark.parametrize(
    "plugin", [{"max_output_tokens": 4096, "clamp_existing": True}], indirect=True
)
def test_clamp_existing_lowers_higher_caps_only(plugin):
    lower = _run_request(plugin, _chat_request(max_tokens=1000))
    assert lower.payload["max_tokens"] == 1000
    assert lower.changed is False

    higher = _run_request(plugin, _chat_request(max_tokens=50000))
    assert higher.payload["max_tokens"] == 4096
    assert higher.changed is True


@pytest.mark.parametrize(
    "plugin", [{"max_output_tokens": 4096, "clamp_existing": True}], indirect=True
)
def test_clamp_existing_handles_inference_config_and_extra_body(plugin):
    bedrock = {"model": "anthropic.claude", "messages": [], "inferenceConfig": {"temperature": 0.2, "maxTokens": 9000}}
    lowered = _run_request(plugin, bedrock, api_mode="bedrock_converse", provider="bedrock")
    assert lowered.payload["inferenceConfig"] == {"temperature": 0.2, "maxTokens": 4096}

    extra = _run_request(plugin, _chat_request(extra_body={"max_tokens": 9000, "top_k": 5}))
    assert extra.payload["extra_body"] == {"max_tokens": 4096, "top_k": 5}


@pytest.mark.parametrize(
    "plugin",
    [
        {"max_output_tokens": 4096},
    ],
    indirect=True,
)
def test_cap_key_matches_hermes_routing(plugin):
    openai_direct = _run_request(
        plugin,
        {"model": "gpt-4o-mini", "messages": []},
        model="gpt-4o-mini",
        provider="openai",
        base_url="https://api.openai.com/v1",
    )
    assert openai_direct.payload["max_completion_tokens"] == 4096
    assert "max_tokens" not in openai_direct.payload

    azure = _run_request(
        plugin,
        {"model": "my-deployment", "messages": []},
        model="my-deployment",
        provider="azure",
        base_url="https://my-resource.openai.azure.com/openai",
    )
    assert azure.payload["max_completion_tokens"] == 4096

    gpt_via_proxy = _run_request(
        plugin,
        {"model": "openai/gpt-5", "messages": []},
        model="openai/gpt-5",
        provider="custom",
        base_url="https://proxy.example/v1",
    )
    assert gpt_via_proxy.payload["max_completion_tokens"] == 4096

    llama_via_proxy = _run_request(
        plugin,
        {"model": "meta-llama/llama-4", "messages": []},
        model="meta-llama/llama-4",
        provider="custom",
        base_url="https://proxy.example/v1",
    )
    assert llama_via_proxy.payload["max_tokens"] == 4096
    assert "max_completion_tokens" not in llama_via_proxy.payload


@pytest.mark.parametrize("plugin", [{"max_output_tokens": 4096}], indirect=True)
def test_api_modes_use_their_own_cap_key(plugin):
    anthropic = _run_request(
        plugin, {"model": "claude-sonnet-4", "messages": []}, api_mode="anthropic_messages", provider="anthropic"
    )
    assert anthropic.payload["max_tokens"] == 4096

    codex = _run_request(
        plugin, {"model": "gpt-5-codex", "input": []}, api_mode="codex_responses", provider="openai"
    )
    assert codex.payload["max_output_tokens"] == 4096
    assert "max_tokens" not in codex.payload

    bedrock = _run_request(
        plugin,
        {"model": "anthropic.claude", "messages": [], "inferenceConfig": {"temperature": 0.1}},
        api_mode="bedrock_converse",
        provider="bedrock",
    )
    assert bedrock.payload["inferenceConfig"] == {"temperature": 0.1, "maxTokens": 4096}


@pytest.mark.parametrize("plugin", [{"max_output_tokens": 4096}], indirect=True)
def test_moa_virtual_provider_is_skipped(plugin):
    result = _run_request(plugin, _chat_request(), provider="moa")
    assert result.changed is False


@pytest.mark.parametrize(
    "plugin",
    [
        {"max_output_tokens": -5},
        {"max_output_tokens": "lots"},
        {"provider_limits": "openrouter=4096"},
        {"model_limits": {"m": "big"}},
        {"turn_output_budget": -1},
        {"clamp_existing": "yes"},
    ],
    indirect=True,
)
def test_invalid_settings_fall_back_to_safe_defaults(plugin):
    result = _run_request(plugin, _chat_request())
    assert result.payload["max_tokens"] == 16384
    result = _run_request(plugin, _chat_request(max_tokens=99999))
    assert result.changed is False  # clamp_existing fell back to False


@pytest.mark.parametrize("plugin", [{"__raw__": None}, {"__entry__": {}}], indirect=True)
def test_missing_or_malformed_settings_entry_does_not_break_request_path(plugin):
    result = _run_request(plugin, _chat_request())
    assert result.payload["max_tokens"] == 16384


