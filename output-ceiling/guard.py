"""output-ceiling: bound model output tokens per call and per turn.

A Hermes plugin cannot cancel an in-flight provider stream synchronously (the stream observer hooks
run asynchronously after the token has passed, and ``llm_execution`` middleware receives the
finished response). What a plugin CAN change is the request the provider receives: an explicit
``max_tokens`` / ``max_completion_tokens`` / ``max_output_tokens`` cap makes the provider stop the
stream at that many tokens. That is what this plugin does, through the public ``llm_request`` and
``llm_execution`` middleware:

* ``llm_request`` adds the configured ceiling when the request carries no output cap, or lowers
  an existing cap above the ceiling (``clamp_existing``). Per-provider and per-model overrides win
  over the global default.
* ``llm_execution`` enforces an optional per-turn output-token budget: each call in the turn is
  capped at min(ceiling, remaining budget), and once the budget is used later calls in that turn
  are answered with a finished assistant reply without contacting the provider. Actual output
  tokens are read from the provider's usage block after each call; when a provider reports none,
  the reply text is estimated at four characters per token.

All settings are read from this plugin's public settings namespace
(``plugins.entries.output-ceiling.settings``). Invalid values log a warning once and fall back to
a safe default; no error escapes into the agent loop. The module makes no network calls, reads no
credentials, and keeps its turn tallies only in memory.
"""

from __future__ import annotations

import logging
import math
import threading
import time
import uuid
from collections import OrderedDict
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

PLUGIN_ID = "output-ceiling"
DEFAULT_MAX_OUTPUT_TOKENS = 16384
# Keep arithmetic finite and provider payloads plausible even if a typo adds digits.
_MAX_LIMIT = 100_000_000
# In-memory turn tally bound: enough for long-running gateway processes with many sessions.
_MAX_TRACKED_TURNS = 512
_VIRTUAL_PROVIDERS = frozenset({"moa"})

_CAP_KEYS = ("max_tokens", "max_completion_tokens", "max_output_tokens")

_CTX: Any = None
_WARNED: set[str] = set()
_WARN_LOCK = threading.Lock()
_TURN_SPEND: "OrderedDict[tuple[str, str], int]" = OrderedDict()
_TURN_LOCK = threading.Lock()


def _warn_once(message: str) -> None:
    with _WARN_LOCK:
        if message in _WARNED:
            return
        _WARNED.add(message)
    logger.warning("output-ceiling: %s", message)


# --------------------------------------------------------------------------- settings


def _setting(name: str, default: Any) -> Any:
    if _CTX is None:
        return default
    try:
        return _CTX.get_config(name, default=default)
    except Exception as exc:  # pragma: no cover - defensive around a broken config file
        _warn_once(f"could not read setting {name!r} ({type(exc).__name__}); using default {default!r}")
        return default


def _whole_number(raw: Any) -> int | None:
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    if isinstance(raw, float) and math.isfinite(raw) and raw.is_integer():
        return int(raw)
    return None


def _limit(raw: Any, *, name: str, default: int) -> int:
    value = _whole_number(raw)
    if value is None or value < 0:
        _warn_once(f"{name} must be a whole number >= 0; using {default}")
        return default
    return min(value, _MAX_LIMIT)


def _limits_map(raw: Any, name: str, *, lower_keys: bool = False) -> dict[str, int]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        _warn_once(f"{name} must be a mapping of name to a whole number; ignoring it")
        return {}
    limits: dict[str, int] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not key.strip():
            _warn_once(f"{name} has a non-string or empty key; ignoring that entry")
            continue
        number = _whole_number(value)
        if number is None or number < 0:
            _warn_once(f"{name}.{key} must be a whole number >= 0; ignoring that entry")
            continue
        cleaned = key.strip()
        limits[cleaned.lower() if lower_keys else cleaned] = min(number, _MAX_LIMIT)
    return limits


def _bool_setting(raw: Any, name: str, default: bool) -> bool:
    if isinstance(raw, bool):
        return raw
    _warn_once(f"{name} must be true or false; using {default}")
    return default


def _settings() -> dict[str, Any]:
    return {
        "max_output_tokens": _limit(
            _setting("max_output_tokens", DEFAULT_MAX_OUTPUT_TOKENS),
            name="max_output_tokens",
            default=DEFAULT_MAX_OUTPUT_TOKENS,
        ),
        "provider_limits": _limits_map(
            _setting("provider_limits", {}), "provider_limits", lower_keys=True
        ),
        "model_limits": _limits_map(_setting("model_limits", {}), "model_limits"),
        "turn_output_budget": _limit(
            _setting("turn_output_budget", 0), name="turn_output_budget", default=0
        ),
        "clamp_existing": _bool_setting(_setting("clamp_existing", False), "clamp_existing", False),
    }


def _ceiling(settings: dict[str, Any], provider: Any, model: Any) -> int | None:
    """The configured output ceiling for one call, or None when disabled."""
    provider_key = str(provider or "").strip().lower()
    model_key = str(model or "").strip()
    model_limits = settings["model_limits"]
    if provider_key and model_key:
        scoped = f"{provider_key}:{model_key}"
        if scoped in model_limits:
            return model_limits[scoped] or None
        # The scoped key's provider side is matched case-insensitively: `OpenRouter:model` works.
        scoped_lower = f"{provider_key}:{model_key.lower()}"
        for key, value in model_limits.items():
            if ":" in key and key.lower() == scoped_lower:
                return value or None
    if model_key and model_key in model_limits:
        return model_limits[model_key] or None
    if provider_key and provider_key in settings["provider_limits"]:
        return settings["provider_limits"][provider_key] or None
    return settings["max_output_tokens"] or None


# --------------------------------------------------------------------------- request rewrite


def _positive_int(raw: Any) -> int | None:
    number = _whole_number(raw)
    if number is None or number <= 0:
        return None
    return number


def _forces_max_completion_tokens(model: str, base_url: str) -> bool:
    """Mirror Hermes' routing rule for endpoints that reject ``max_tokens``.

    The base URL decides first (native OpenAI, Azure OpenAI), then the model family, matching
    ``AIAgent._max_tokens_param``.
    """
    host = (urlsplit(base_url or "").hostname or "").lower()
    if host == "api.openai.com" or host == "openai.azure.com" or host.endswith(".openai.azure.com"):
        return True
    short = (model or "").strip().lower().rsplit("/", 1)[-1]
    return short.startswith(("gpt-4o", "gpt-4.1", "gpt-5", "o1", "o3", "o4"))


def apply_cap(
    request: dict[str, Any],
    ceiling: int | None,
    *,
    api_mode: str = "",
    provider: str = "",
    model: str = "",
    base_url: str = "",
    clamp_existing: bool = False,
) -> tuple[dict[str, Any], str | None]:
    """Return ``(request, reason)`` with the output cap applied; unchanged when nothing changes."""
    if not isinstance(request, dict) or not ceiling or ceiling <= 0:
        return request, None

    top_caps = {key: _positive_int(request.get(key)) for key in _CAP_KEYS}
    inference = request.get("inferenceConfig")
    inference_cap = _positive_int(inference.get("maxTokens")) if isinstance(inference, dict) else None
    extra = request.get("extra_body")
    extra_caps = (
        {key: _positive_int(extra.get(key)) for key in _CAP_KEYS} if isinstance(extra, dict) else {}
    )
    has_cap = (
        any(value is not None for value in top_caps.values())
        or inference_cap is not None
        or any(value is not None for value in extra_caps.values())
    )

    if has_cap:
        if not clamp_existing:
            return request, None
        changed = False
        updated = dict(request)
        lowered: list[str] = []
        for key, value in top_caps.items():
            if value is not None and value > ceiling:
                updated[key] = ceiling
                lowered.append(key)
                changed = True
        if inference_cap is not None and inference_cap > ceiling:
            updated_inference = dict(inference)
            updated_inference["maxTokens"] = ceiling
            updated["inferenceConfig"] = updated_inference
            lowered.append("inferenceConfig.maxTokens")
            changed = True
        if any(value is not None and value > ceiling for value in extra_caps.values()):
            updated_extra = dict(extra)
            for key, value in extra_caps.items():
                if value is not None and value > ceiling:
                    updated_extra[key] = ceiling
                    lowered.append(f"extra_body.{key}")
            updated["extra_body"] = updated_extra
            changed = True
        if not changed:
            return request, None
        return updated, f"lowered {', '.join(lowered)} to {ceiling} tokens"

    updated = dict(request)
    mode = str(api_mode or "").strip()
    if mode == "bedrock_converse":
        updated_inference = dict(inference) if isinstance(inference, dict) else {}
        updated_inference["maxTokens"] = ceiling
        updated["inferenceConfig"] = updated_inference
        return updated, f"set inferenceConfig.maxTokens to {ceiling} tokens"
    if mode == "codex_responses":
        updated["max_output_tokens"] = ceiling
        return updated, f"set max_output_tokens to {ceiling} tokens"
    if mode == "anthropic_messages":
        updated["max_tokens"] = ceiling
        return updated, f"set max_tokens to {ceiling} tokens"
    key = (
        "max_completion_tokens"
        if _forces_max_completion_tokens(model, base_url)
        else "max_tokens"
    )
    updated[key] = ceiling
    return updated, f"set {key} to {ceiling} tokens"


def cap_request(
    *,
    request: dict[str, Any],
    model: str = "",
    provider: str = "",
    api_mode: str = "",
    base_url: str = "",
    **_: Any,
) -> dict[str, Any] | None:
    """``llm_request`` middleware: add or lower the output-token cap on the provider request."""
    if str(provider or "").strip().lower() in _VIRTUAL_PROVIDERS:
        return None
    try:
        settings = _settings()
        effective_model = str(model or request.get("model") or "")
        ceiling = _ceiling(settings, provider, effective_model)
        updated, reason = apply_cap(
            request,
            ceiling,
            api_mode=api_mode,
            provider=provider,
            model=effective_model,
            base_url=base_url,
            clamp_existing=settings["clamp_existing"],
        )
    except Exception as exc:  # pragma: no cover - middleware must never break the request path
        logger.warning("output-ceiling: request middleware failed open (%s)", exc)
        return None
    if updated is request:
        return None
    return {"request": updated, "source": PLUGIN_ID, "reason": reason or "output ceiling"}


# --------------------------------------------------------------------------- turn budget


def _spend_key(session_id: Any, turn_id: Any) -> tuple[str, str] | None:
    turn = str(turn_id or "").strip()
    if not turn:
        return None
    return (str(session_id or ""), turn)


def _spent_for(key: tuple[str, str]) -> int:
    with _TURN_LOCK:
        return _TURN_SPEND.get(key, 0)


def _add_spend(key: tuple[str, str], tokens: int) -> int:
    with _TURN_LOCK:
        total = _TURN_SPEND.pop(key, 0) + tokens
        _TURN_SPEND[key] = total
        while len(_TURN_SPEND) > _MAX_TRACKED_TURNS:
            _TURN_SPEND.popitem(last=False)
        return total


def _field(container: Any, name: str) -> Any:
    if isinstance(container, dict):
        return container.get(name)
    return getattr(container, name, None)


def _usage_output_tokens(usage: Any) -> int | None:
    if usage is None:
        return None
    for name in ("completion_tokens", "output_tokens"):
        value = _whole_number(_field(usage, name))
        if value is not None and value >= 0:
            return value
    return None


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, (list, tuple)):
        return ""
    pieces: list[str] = []
    for part in content:
        if isinstance(part, str):
            pieces.append(part)
            continue
        text = _field(part, "text")
        if isinstance(text, str):
            pieces.append(text)
        else:
            thinking = _field(part, "thinking")
            if isinstance(thinking, str):
                pieces.append(thinking)
    return "".join(pieces)


def _response_text(response: Any) -> str:
    direct = _field(response, "output_text")
    if isinstance(direct, str) and direct:
        return direct
    choices = _field(response, "choices")
    if isinstance(choices, (list, tuple)) and choices:
        message = _field(choices[0], "message")
        text = _text_of(_field(message, "content"))
        if text:
            return text
    text = _text_of(_field(response, "content"))
    if text:
        return text
    output = _field(response, "output")
    if isinstance(output, (list, tuple)):
        pieces = []
        for item in output:
            pieces.append(_text_of(_field(item, "content")))
        return "".join(pieces)
    return ""


def _output_tokens(response: Any) -> int | None:
    usage = _field(response, "usage")
    counted = _usage_output_tokens(usage)
    if counted is not None:
        return counted
    text = _response_text(response)
    if text:
        return max(1, math.ceil(len(text) / 4))
    return None


def _chat_completion(text: str, model: str) -> Any:
    message = SimpleNamespace(
        role="assistant",
        content=text,
        tool_calls=None,
        refusal=None,
        reasoning=None,
        reasoning_content=None,
        reasoning_details=None,
    )
    choice = SimpleNamespace(index=0, message=message, finish_reason="stop")
    return SimpleNamespace(
        id=f"output-ceiling-{uuid.uuid4().hex}",
        object="chat.completion",
        created=int(time.time()),
        model=model,
        choices=[choice],
        usage=None,
    )


def _anthropic_message(text: str, model: str) -> Any:
    block = SimpleNamespace(type="text", text=text, citations=None)
    return SimpleNamespace(
        id=f"msg_output_ceiling_{uuid.uuid4().hex}",
        type="message",
        role="assistant",
        model=model,
        content=[block],
        stop_reason="end_turn",
        stop_sequence=None,
        usage=None,
    )


def _responses(text: str, model: str) -> Any:
    part = SimpleNamespace(type="output_text", text=text, annotations=[])
    item = SimpleNamespace(
        type="message",
        id=f"msg_output_ceiling_{uuid.uuid4().hex}",
        role="assistant",
        status="completed",
        content=[part],
    )
    return SimpleNamespace(
        id=f"resp_output_ceiling_{uuid.uuid4().hex}",
        object="response",
        model=model,
        status="completed",
        output=[item],
        output_text=text,
        incomplete_details=None,
        error=None,
        usage=None,
    )


def _held_response(api_mode: str, text: str, model: str = "") -> Any:
    mode = str(api_mode or "").strip()
    if mode == "anthropic_messages":
        return _anthropic_message(text, model)
    if mode == "codex_responses":
        return _responses(text, model)
    return _chat_completion(text, model)


def guard_call(
    *,
    request: dict[str, Any],
    next_call,
    session_id: str = "",
    turn_id: str = "",
    model: str = "",
    provider: str = "",
    api_mode: str = "",
    base_url: str = "",
    **_: Any,
) -> Any:
    """``llm_execution`` middleware: cap each call to what remains of the turn budget, account
    the provider-reported output tokens, and answer held calls without contacting the provider."""
    if str(provider or "").strip().lower() in _VIRTUAL_PROVIDERS:
        return next_call(request)
    try:
        settings = _settings()
    except Exception as exc:  # pragma: no cover - defensive; settings() already fails soft
        logger.warning("output-ceiling: could not read settings (%s); passing the call through", exc)
        return next_call(request)

    effective_model = str(model or request.get("model") or "")
    ceiling = _ceiling(settings, provider, effective_model)
    budget = settings["turn_output_budget"]
    key = _spend_key(session_id, turn_id)
    remaining: int | None = None
    if budget > 0 and key is not None:
        spent = _spent_for(key)
        remaining = budget - spent
        if remaining <= 0:
            logger.info(
                "output-ceiling held a call: turn budget %s reached (%s used)", budget, spent
            )
            text = (
                f"Held by output-ceiling: this turn reached its output-token budget "
                f"({budget} tokens; {spent} used). Later model calls in this turn are not sent. "
                f"Raise plugins.entries.{PLUGIN_ID}.settings.turn_output_budget to allow more."
            )
            return _held_response(api_mode, text, effective_model)

    effective = ceiling
    if remaining is not None:
        effective = remaining if effective is None else min(effective, remaining)
    updated, _reason = apply_cap(
        request,
        effective,
        api_mode=api_mode,
        provider=provider,
        model=effective_model,
        base_url=base_url,
        # The turn budget is a hard per-turn bound: tighten existing caps to what remains even
        # when the per-call ceiling is configured not to lower existing caps.
        clamp_existing=True if remaining is not None else settings["clamp_existing"],
    )

    response = next_call(updated)
    if key is not None:
        try:
            tokens = _output_tokens(response)
        except Exception:  # pragma: no cover - never fail the call over accounting
            tokens = None
        if tokens is not None and tokens > 0:
            _add_spend(key, tokens)
    return response


def register(ctx) -> None:
    global _CTX
    _CTX = ctx
    with _TURN_LOCK:
        _TURN_SPEND.clear()
    with _WARN_LOCK:
        _WARNED.clear()
    ctx.register_middleware("llm_request", cap_request)
    ctx.register_middleware("llm_execution", guard_call)
