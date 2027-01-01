"""GitHub Copilot wire quirks: per-model api_mode, editor/initiator/vision headers, max-tokens param.

Fills the generic ProviderProfile wire seams (``providers/base.py`` L1 block). Every hook here is
pure and answers from the arguments alone, except ``api_mode_for_model`` with an ``api_key``, which
may read the account's cached live catalog to normalize the model id and choose its HTTP wire.
"""

from __future__ import annotations

import re
from typing import Any, Optional

from .helpers import base_url_host_matches, base_url_hostname

# Copilot's own API host family (individual, business and enterprise subdomains).
_COPILOT_HOST = "githubcopilot.com"
# Hosts whose first call of a user turn carries ``x-initiator: user`` (Hermes core's set). Every other host,
# including the plan hosts the token exchange hands out (api.individual./api.business./api.enterprise.),
# keeps the client default ``agent`` by design; see README § Premium requests.
_INITIATOR_HOSTS = ("api.githubcopilot.com", "models.github.ai")
_HTTP_API_MODES = {
    "/chat/completions": "chat_completions",
    "/responses": "codex_responses",
    "/messages": "anthropic_messages",
}
_DUAL_RESPONSES_PREFIXES = ("mai-code-",)
_DUAL_ANTHROPIC_PREFIXES = ("claude-",)


def is_copilot_host(base_url: str) -> bool:
    host = base_url_hostname(str(base_url or "")) or ""
    # GHEC Copilot is served from copilot-api.<enterprise>.ghe.com, not a *.githubcopilot.com
    # host (#41). Recognise it so the required Editor-Version / integration headers are sent.
    if host.startswith("copilot-api.") and host.endswith(".ghe.com"):
        return True
    return base_url_host_matches(str(base_url or ""), _COPILOT_HOST)


def _prefers_dual_endpoint_responses(model_id: str) -> bool:
    lower = model_id.lower()
    if lower.startswith(_DUAL_RESPONSES_PREFIXES):
        return True
    match = re.match(r"^gpt-(\d+)", lower)
    return bool(match) and int(match.group(1)) >= 5 and not lower.startswith("gpt-5-mini")


def _prefers_dual_endpoint_anthropic(model_id: str) -> bool:
    return model_id.lower().startswith(_DUAL_ANTHROPIC_PREFIXES)


def requires_anthropic_messages_api(model_id: str) -> bool:
    return _prefers_dual_endpoint_anthropic(model_id)


def requires_responses_api(model_id: str) -> bool:
    """Offline defaults: GPT-5+ except ``gpt-5-mini``, MAI-Code, and Grok use Responses.

    Catalog HTTP endpoints take precedence when available; this also serves core's keyless hooks.
    """
    if model_id.lower().startswith("grok-"):
        return True
    return _prefers_dual_endpoint_responses(model_id)


def _catalog_http_modes(model_id: str, catalog: list[dict[str, Any]]) -> set[str]:
    item = next((item for item in catalog if str(item.get("id") or "").strip() == model_id), {})
    endpoints = item.get("supported_endpoints")
    modes = set()
    for endpoint in endpoints if isinstance(endpoints, list) else []:
        if not isinstance(endpoint, str):
            continue
        endpoint = endpoint.strip().lower().rstrip("/")
        if endpoint.startswith("/v1/"):
            endpoint = endpoint[3:]
        if endpoint in _HTTP_API_MODES:
            modes.add(_HTTP_API_MODES[endpoint])
    return modes


def model_api_mode(
    model_id: Optional[str], *, catalog: Optional[list[dict[str, Any]]] = None,
    api_key: Optional[str] = None) -> str:
    """An exclusive catalog HTTP endpoint wins; dual-endpoint models use Responses for GPT-5+
    (except ``gpt-5-mini``) and MAI-Code, else Chat Completions.

    Claude stays on Copilot's OpenAI-compatible auth path, not the native Anthropic adapter.
    A WebSocket advertisement is not evidence of HTTP Responses support.
    """
    from .catalog import fetch_github_model_catalog, normalize_copilot_model_id

    if catalog is None and api_key:  # fetch once so normalize + endpoint check share it
        catalog = fetch_github_model_catalog(api_key=api_key) or []
    normalized = normalize_copilot_model_id(model_id, catalog=catalog or [])
    modes = _catalog_http_modes(normalized, catalog or [])
    if len(modes) == 1:
        return next(iter(modes))
    if modes:
        if "anthropic_messages" in modes and _prefers_dual_endpoint_anthropic(normalized):
            return "anthropic_messages"
        if "codex_responses" in modes and _prefers_dual_endpoint_responses(normalized):
            return "codex_responses"
        return "chat_completions"
    if normalized and requires_anthropic_messages_api(normalized):
        return "anthropic_messages"
    if normalized and requires_responses_api(normalized):
        return "codex_responses"
    return "chat_completions"


def editor_headers(*, is_vision: bool = False, token: str = "") -> dict[str, str]:
    from .credentials import copilot_request_headers

    return copilot_request_headers(is_agent_turn=True, is_vision=is_vision, token=token)


class CopilotWireMixin:
    """ProviderProfile wire hooks for the Copilot API."""

    def api_mode_for_model(self, model: str, *, api_key: str | None = None) -> str | None:
        # Keyless init/aux/fallback hooks are pure: normalize IDs but never borrow another account's cache.
        return model_api_mode(model, catalog=[] if api_key is None else None, api_key=api_key)

    def client_headers(
        self, *, base_url: str, api_key: str = "", has_images: bool = False,
    ) -> dict[str, str] | None:
        return editor_headers(is_vision=has_images, token=api_key) if is_copilot_host(base_url) else None

    def request_headers(self, *, base_url: str, model: str = "", user_initiated: bool = False) -> dict[str, str]:
        # First call of a user turn says ``user``; follow-ups keep the client default ``x-initiator: agent``.
        if user_initiated and any(base_url_host_matches(base_url, h) for h in _INITIATOR_HOSTS):
            return {"x-initiator": "user"}
        return {}

    def max_tokens_param(self, *, base_url: str, model: str = "") -> str | None:
        host = base_url_hostname(str(base_url or "")) or ""
        return "max_completion_tokens" if host.endswith("." + _COPILOT_HOST) else None
