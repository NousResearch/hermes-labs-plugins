"""A held call's reply, in the shape of the API the session's model is on.

``llm_execution`` middleware may replace the provider call (documented contract: "Wrap or replace
the actual provider call ... Return the same response shape Hermes expects from the provider
adapter"). A held call returns one of these instead of calling ``next_call``: an ordinary,
finished assistant reply with no tool calls and no usage, so the turn ends with the reason, is
not retried and never reaches a fallback provider.
"""

from __future__ import annotations

import time
import uuid
from types import SimpleNamespace
from typing import Any


def _chat_completion(text: str, model: str) -> Any:
    message = SimpleNamespace(role="assistant", content=text, tool_calls=None, refusal=None,
                              reasoning=None, reasoning_content=None, reasoning_details=None)
    choice = SimpleNamespace(index=0, message=message, finish_reason="stop")
    return SimpleNamespace(id=f"spend-reserve-{uuid.uuid4().hex}", object="chat.completion",
                           created=int(time.time()), model=model, choices=[choice], usage=None)


def _anthropic_message(text: str, model: str) -> Any:
    block = SimpleNamespace(type="text", text=text, citations=None)
    return SimpleNamespace(id=f"msg_spend_reserve_{uuid.uuid4().hex}", type="message", role="assistant",
                           model=model, content=[block], stop_reason="end_turn", stop_sequence=None,
                           usage=None)


def _responses(text: str, model: str) -> Any:
    part = SimpleNamespace(type="output_text", text=text, annotations=[])
    item = SimpleNamespace(type="message", id=f"msg_spend_reserve_{uuid.uuid4().hex}", role="assistant",
                           status="completed", content=[part])
    return SimpleNamespace(id=f"resp_spend_reserve_{uuid.uuid4().hex}", object="response",
                           model=model, status="completed", output=[item], output_text=text,
                           incomplete_details=None, error=None, usage=None)


_BUILDERS = {
    "anthropic_messages": _anthropic_message,
    "codex_responses": _responses,
}


def held_response(api_mode: str, text: str, model: str = "") -> Any:
    """The reply for *api_mode*; every other mode (chat completions, Bedrock Converse's
    normalized namespace, external-process providers) reads the chat-completions shape."""
    return _BUILDERS.get(str(api_mode or ""), _chat_completion)(text, model)
