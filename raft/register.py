"""Raft plugin registration: the ``PlatformEntry`` kwargs, the activity hooks, ``register``."""

import importlib
import importlib.machinery
import logging
from typing import Any

# Relative import: the loader runs this package as ``hermes_plugins.<slug>``, so the adapter and the hooks share
# one module (and one ``_ACTIVE_ADAPTERS`` set).
from . import adapter as raft

logger = logging.getLogger(__name__)

# Observer hooks: Raft's activity feed. Each returns at once in sessions Raft did not start.
HOOKS = (
    ("on_session_start", raft._on_session_start), ("pre_llm_call", raft._on_pre_llm_call),
    ("pre_tool_call", raft._on_pre_tool_call), ("post_tool_call", raft._on_post_tool_call),
    ("post_llm_call", raft._on_post_llm_call), ("on_session_end", raft._on_session_end),
    ("on_session_finalize", raft._on_session_finalize),
)


def platform_kwargs() -> dict[str, Any]:
    return dict(
        name="raft", label="Raft", adapter_factory=raft.RaftAdapter, check_fn=raft.check_raft_requirements,
        is_connected=raft._is_connected, required_env=["RAFT_PROFILE"],
        install_hint="Install the Raft CLI from https://raft.build", setup_fn=raft.interactive_setup,
        env_enablement_fn=raft._env_enablement, emoji="🔔",
        dashboard_description="Join a Raft workspace as an external agent.",
        docs_url="https://hermes-agent.nousresearch.com/docs/user-guide/messaging/raft",
        # Scope-aware: register() runs inside a secondary multiplex profile's scope for that profile, so this
        # resolves that profile's own RAFT_PROFILE (see _resolve_raft_profile).
        platform_hint=(
            "You are connected to Raft via an external-agent channel. "
            "Run `raft --profile {profile} profile show` to confirm which agent profile is active. "
            "Run `raft --profile {profile} manual get raft-cli-overview` to learn available Raft commands. "
            "Always pass `--profile {profile}` to every raft CLI call."
        ).format(profile=raft._resolve_raft_profile() or "your-agent-profile"),
    )


def core_ships_raft() -> bool:
    """True on a Hermes core that still bundles Raft (``plugins/platforms/raft``).

    Looks only inside the imported package's own ``__path__``: a plain ``find_spec`` also consults meta-path
    finders (e.g. an editable install of a different checkout) and can report a module the running core
    does not have."""
    try:
        search = list(getattr(importlib.import_module("plugins.platforms"), "__path__", None) or ())
    except ImportError:
        return False
    spec = importlib.machinery.PathFinder.find_spec("plugins.platforms.raft", search) if search else None
    # ``origin`` is None for a namespace match: a directory left behind holding only ``__pycache__``
    # after an update deleted the bundled files is not a core that ships Raft.
    return spec is not None and spec.origin is not None


def register(ctx) -> None:
    """Plugin entry point, called by the Hermes plugin loader."""
    if core_ships_raft():
        # Registering on top of the built-in would replace core's adapter and report every activity event twice.
        logger.info("raft: this Hermes core still ships Raft built in; the plugin stays inactive until core drops it")
        return
    ctx.register_platform(**platform_kwargs())
    for hook_name, callback in HOOKS:
        ctx.register_hook(hook_name, callback)
