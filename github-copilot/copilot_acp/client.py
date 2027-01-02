"""GitHub Copilot CLI (``copilot --acp --stdio``) client: the generic ACP client plus Copilot's quirks."""

from __future__ import annotations

from contextvars import ContextVar
from typing import Any

from agent.acp_client import ACPClient

from .catalog import FUSION_TIERS

# Stderr fingerprint of the deprecated `gh copilot` extension. Require BOTH the product name
# AND a deprecation marker: the NEW `@github/copilot` CLI legitimately mentions "copilot-cli".
_DEPRECATION_REQUIRED = ("gh-copilot",)
_DEPRECATION_MARKERS = ("has been deprecated", "no commands will be executed")
_DEPRECATED_CLI_ERROR = (
    "Hermes ACP mode requires the NEW GitHub Copilot CLI (github.com/github/copilot-cli), but the binary it just "
    "spawned is the deprecated `gh copilot` extension.\n\n"
    "Install the new CLI:\n  npm install -g @github/copilot\n  # then verify with: copilot --help\n\n"
    "If `copilot` already resolves to the new CLI but you still see this,\npoint Hermes at it explicitly:\n"
    "  export HERMES_COPILOT_ACP_COMMAND=/path/to/new/copilot\n\n"
    "Alternative: use the `copilot` provider (no ACP, hits the Copilot API\ndirectly with a Copilot subscription "
    "token) via `hermes setup`.\n\nOriginal error:\n"
)


def is_gh_copilot_deprecation_message(stderr_text: str) -> bool:
    """True iff stderr looks like the deprecated gh-copilot extension's banner."""
    lower = stderr_text.lower()
    return any(req in lower for req in _DEPRECATION_REQUIRED) and any(m in lower for m in _DEPRECATION_MARKERS)


class CopilotACPClient(ACPClient):
    """ACP client for the GitHub Copilot CLI."""

    # Same launch spec as the copilot-acp profile's process_* fields (the fallback when a
    # caller passes no command/args).
    default_command = "copilot"
    default_args = ("--acp", "--stdio")
    command_env_vars = ("HERMES_COPILOT_ACP_COMMAND", "COPILOT_CLI_PATH")
    args_env_var = "HERMES_COPILOT_ACP_ARGS"
    marker_base_url = "acp://copilot"
    placeholder_model = "copilot-acp"
    label = "Copilot ACP"
    missing_command_hint = "Install GitHub Copilot CLI or set HERMES_COPILOT_ACP_COMMAND/COPILOT_CLI_PATH."
    # The CLI keeps its own login (Hermes never reads it); `copilot login` is its terminal sign-in command.
    auth_required_hint = "Run `copilot login` to sign in to the GitHub Copilot CLI."
    unsupported_transport_hint = (
        "Either install a CLI that ships with --acp support (e.g. `@github/copilot` late 2025+), or set "
        "HERMES_COPILOT_ACP_COMMAND / HERMES_COPILOT_ACP_ARGS to a working pair.")

    # ACPClient sets _acp_args once and reads it at spawn. Auxiliary calls can
    # overlap on the same client: scope the override to this request, keeping
    # all processes on the original client's close/cancellation path.
    @property
    def _acp_args(self) -> list[str]:
        return self._launch_args.get()

    @_acp_args.setter
    def _acp_args(self, args: list[str]) -> None:
        self._launch_args = ContextVar("copilot_launch_args", default=args)

    def _run_prompt(self, prompt_text: str, *, timeout_seconds: float,
                    model: str | None = None) -> tuple[str, str]:
        tier = FUSION_TIERS.get((model or "").strip())
        if not tier or not self._select_model:
            return super()._run_prompt(prompt_text, timeout_seconds=timeout_seconds, model=model)

        routing = {"--model", "--auto-tier", "--fusion-tier", "--reasoning-effort", "--"}
        for arg in self._acp_args:
            flag = arg.partition("=")[0]
            if flag in routing:
                raise ValueError(f"Remove {flag} from HERMES_COPILOT_ACP_ARGS before selecting Copilot Fusion.")

        token = self._launch_args.set([*self._acp_args, "--model", "fusion", "--fusion-tier", tier])
        try:
            # ACP advertises `auto` and rejects the Fusion ids as session model
            # switches. Let the CLI use the routing tier chosen at launch.
            return super()._run_prompt(prompt_text, timeout_seconds=timeout_seconds, model=None)
        finally:
            self._launch_args.reset(token)

    def model_entry_disabled(self, entry: dict[str, Any]) -> bool:
        """Copilot marks org-policy-disabled models with ``_meta.copilotEnablement: disabled``."""
        return str((entry.get("_meta") or {}).get("copilotEnablement") or "").strip().lower() == "disabled"

    def early_exit_error(self, stderr_text: str) -> str | None:
        return _DEPRECATED_CLI_ERROR + stderr_text if is_gh_copilot_deprecation_message(stderr_text) else None
