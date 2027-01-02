"""IRC plugin registration: the ``PlatformEntry`` kwargs and ``register``."""

import importlib
import importlib.machinery
import logging
from typing import Any

# Relative import: the loader runs this package as ``hermes_plugins.<slug>``, so the registry and the standalone
# sender share one adapter module.
from .adapter import (
    IRCAdapter, _env_enablement, _standalone_send, check_requirements, interactive_setup, is_connected,
    validate_config,
)
from .tools import register_tools

logger = logging.getLogger(__name__)

# System-prompt platform hint (PlatformEntry.platform_hint); cached-prompt bytes, keep stable.
_PLATFORM_HINT = (
    "You are chatting via IRC. IRC does not support markdown formatting "
    "— use plain text only. Messages are limited to ~450 characters per "
    "line (long messages are automatically split). In channels, users "
    "address you by prefixing your nick. Keep responses concise and "
    "conversational."
)


def platform_kwargs() -> dict[str, Any]:
    return dict(
        name="irc", label="IRC", adapter_factory=IRCAdapter, check_fn=check_requirements,
        validate_config=validate_config, is_connected=is_connected,
        required_env=["IRC_SERVER", "IRC_CHANNEL", "IRC_NICKNAME"],
        install_hint="No extra packages needed (stdlib only)", setup_fn=interactive_setup,
        env_enablement_fn=_env_enablement,  # env-only setups show in gateway status
        cron_deliver_env_var="IRC_HOME_CHANNEL",  # defaults to IRC_CHANNEL (see _env_enablement)
        standalone_sender_fn=_standalone_send,  # cron running separately from the gateway
        allowed_users_env="IRC_ALLOWED_USERS", allow_all_env="IRC_ALLOW_ALL_USERS",
        max_message_length=450,  # IRC line limit after protocol overhead
        emoji="💬",
        pii_safe=False,  # IRC doesn't have phone numbers to redact
        allow_update_command=True, platform_hint=_PLATFORM_HINT, display_tier="low",  # cannot edit messages
        dashboard_description="Relay messages between an IRC channel (or DMs) and Hermes.",
        docs_url="https://hermes-agent.nousresearch.com/docs/user-guide/messaging/irc",
    )


def core_ships_irc() -> bool:
    """True on a Hermes core that still bundles IRC (``plugins/platforms/irc``).

    Looks only inside the imported package's own ``__path__``: a plain ``find_spec`` also consults meta-path
    finders (e.g. an editable install of a different checkout) and can report a module the running core
    does not have."""
    try:
        search = list(getattr(importlib.import_module("plugins.platforms"), "__path__", None) or ())
    except ImportError:
        return False
    spec = importlib.machinery.PathFinder.find_spec("plugins.platforms.irc", search) if search else None
    # ``origin`` is None for a namespace match: a directory left behind holding only ``__pycache__``
    # after an update deleted the bundled files is not a core that ships IRC.
    return spec is not None and spec.origin is not None


def register(ctx) -> None:
    """Plugin entry point, called by the Hermes plugin loader."""
    if core_ships_irc():
        # Registering on top of the built-in would replace core's adapter.
        logger.info("irc: this Hermes core still ships IRC built in; the plugin stays inactive until core drops it")
        return
    ctx.register_platform(**platform_kwargs())
    register_tools(ctx)
