"""output-ceiling plugin tests: per-turn output budget through Hermes' real llm_execution chain."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from hermes_cli.middleware import run_llm_execution_middleware


def _chat_request(**extra):
    return {"model": "moonshotai/kimi-k3.1-pro", "messages": [{"role": "user", "content": "hi"}], **extra}


def _chat_response(text="ok", completion_tokens=None):
    usage = (
        SimpleNamespace(
            completion_tokens=completion_tokens,
            prompt_tokens=10,
            total_tokens=10 + completion_tokens,
        )
        if completion_tokens is not None
        else None
    )
    message = SimpleNamespace(role="assistant", content=text, tool_calls=None)
    choice = SimpleNamespace(index=0, message=message, finish_reason="stop")
    return SimpleNamespace(
        id="resp-1", object="chat.completion", created=0, model="test", choices=[choice], usage=usage
    )


def _exec_kwargs(turn_id="turn-1", session_id="session-1", **overrides):
    kwargs = {
        "task_id": "task-1",
        "turn_id": turn_id,
        "session_id": session_id,
        "model": "moonshotai/kimi-k3.1-pro",
        "provider": "openrouter",
        "base_url": "https://openrouter.ai/api/v1",
        "api_mode": "chat_completions",
    }
    kwargs.update(overrides)
    return kwargs


def _run(next_call, request=None, **kwargs):
    return run_llm_execution_middleware(
        request if request is not None else _chat_request(), next_call, **_exec_kwargs(**kwargs)
    )


@pytest.mark.parametrize(
    "plugin", [{"max_output_tokens": 10000, "turn_output_budget": 5000}], indirect=True
)
def test_turn_budget_tightens_caps_and_holds_after_exhaustion(plugin):
    calls = []
    usage = iter([3000, 2500])

    def next_call(payload):
        calls.append(payload)
        return _chat_response(completion_tokens=next(usage))

    request = _chat_request()
    first = _run(next_call, request=request)
    assert first.choices[0].message.content == "ok"
    assert calls[0]["max_tokens"] == 5000  # min(ceiling 10000, remaining 5000)
    assert calls[0] is not request  # a fresh dict is sent, the caller's is untouched
    assert request == _chat_request()

    second = _run(next_call)
    assert second.choices[0].message.content == "ok"
    assert calls[1]["max_tokens"] == 2000  # 5000 budget - 3000 used

    held = _run(next_call)
    assert len(calls) == 2  # the provider was not called
    assert held.choices[0].finish_reason == "stop"
    assert held.choices[0].message.tool_calls is None
    assert "output-token budget" in held.choices[0].message.content
    assert held.usage is None


@pytest.mark.parametrize(
    "plugin", [{"max_output_tokens": 10000, "turn_output_budget": 5000}], indirect=True
)
def test_turn_budget_is_per_turn_and_requires_turn_id(plugin):
    calls = []

    def next_call(payload):
        calls.append(payload)
        return _chat_response(completion_tokens=5000)

    _run(next_call)
    assert calls[-1]["max_tokens"] == 5000
    held = _run(next_call)
    assert len(calls) == 1
    assert "output-token budget" in held.choices[0].message.content

    other_turn = _run(next_call, turn_id="turn-2")
    assert other_turn.choices[0].message.content == "ok"
    assert calls[-1]["max_tokens"] == 5000  # a new turn starts with the full budget

    no_turn = _run(next_call, turn_id="")
    assert no_turn.choices[0].message.content == "ok"
    assert calls[-1]["max_tokens"] == 10000  # no turn id: only the per-call ceiling applies


@pytest.mark.parametrize(
    "plugin",
    [{"max_output_tokens": 100000, "turn_output_budget": 5000, "clamp_existing": False}],
    indirect=True,
)
def test_turn_budget_tightens_existing_higher_cap_even_when_clamp_off(plugin):
    calls = []

    def next_call(payload):
        calls.append(payload)
        return _chat_response(completion_tokens=0)

    request = _chat_request(max_tokens=30000)
    _run(next_call, request=request)
    assert calls[0]["max_tokens"] == 5000
    assert request["max_tokens"] == 30000  # the caller's request dict is not mutated


@pytest.mark.parametrize(
    "plugin", [{"max_output_tokens": 100000, "turn_output_budget": 5000}], indirect=True
)
def test_missing_usage_is_estimated_from_reply_text(plugin):
    calls = []

    def next_call(payload):
        calls.append(payload)
        if len(calls) == 1:
            return _chat_response(text="x" * 400, completion_tokens=None)
        return _chat_response(completion_tokens=0)

    _run(next_call)
    _run(next_call)
    assert calls[1]["max_tokens"] == 4900  # 400 chars / 4 = 100 tokens used


@pytest.mark.parametrize(
    "plugin", [{"max_output_tokens": 0, "turn_output_budget": 5000}], indirect=True
)
def test_budget_alone_caps_calls_when_per_call_ceiling_is_disabled(plugin):
    calls = []

    def next_call(payload):
        calls.append(payload)
        return _chat_response(completion_tokens=0)

    _run(next_call)
    assert calls[0]["max_tokens"] == 5000


@pytest.mark.parametrize(
    "plugin", [{"max_output_tokens": 10000, "turn_output_budget": 5000}], indirect=True
)
def test_downstream_exception_propagates_and_spend_is_not_recorded(plugin):
    calls = []

    def failing(payload):
        calls.append(payload)
        raise RuntimeError("provider down")

    with pytest.raises(RuntimeError, match="provider down"):
        _run(failing)

    def succeeding(payload):
        calls.append(payload)
        return _chat_response(completion_tokens=0)

    _run(succeeding)
    assert calls[1]["max_tokens"] == 5000  # the failed call did not consume budget


@pytest.mark.parametrize(
    "plugin", [{"max_output_tokens": 100000, "turn_output_budget": 1000}], indirect=True
)
def test_held_reply_has_the_shape_of_the_session_api(plugin):
    calls = []

    def next_call(payload):
        calls.append(payload)
        return _chat_response(completion_tokens=1000)

    _run(next_call)
    assert calls[0]["max_tokens"] == 1000

    def must_not_call(payload):  # pragma: no cover - the assertion catches a call
        raise AssertionError("provider must not be called for a held turn")

    anthropic = _run(
        must_not_call,
        request={"model": "claude-sonnet-4", "messages": [], "max_tokens": 1000},
        api_mode="anthropic_messages",
        model="claude-sonnet-4",
        provider="anthropic",
        base_url="https://api.anthropic.com",
    )
    assert anthropic.stop_reason == "end_turn"
    assert "output-token budget" in anthropic.content[0].text
    assert anthropic.model == "claude-sonnet-4"

    codex = _run(
        must_not_call,
        request={"model": "gpt-5-codex", "input": [], "max_output_tokens": 1000},
        api_mode="codex_responses",
        model="gpt-5-codex",
        provider="openai",
        base_url="https://api.openai.com/v1",
    )
    assert codex.status == "completed"
    assert "output-token budget" in codex.output_text
    assert codex.output[0].content[0].text == codex.output_text

    bedrock = _run(
        must_not_call,
        request={"model": "anthropic.claude", "messages": [], "inferenceConfig": {"maxTokens": 1000}},
        api_mode="bedrock_converse",
        model="anthropic.claude",
        provider="bedrock",
        base_url="https://bedrock-runtime.us-east-1.amazonaws.com",
    )
    assert bedrock.choices[0].finish_reason == "stop"
    assert "output-token budget" in bedrock.choices[0].message.content


def test_default_settings_add_ceiling_in_execution_path_and_pass_response_through(plugin):
    calls = []
    sentinel = _chat_response(text="provider reply", completion_tokens=12)

    def next_call(payload):
        calls.append(payload)
        return sentinel

    request = _chat_request()
    response = _run(next_call, request=request)
    assert response is sentinel
    assert calls[0]["max_tokens"] == 16384
    assert request == _chat_request()  # untouched
