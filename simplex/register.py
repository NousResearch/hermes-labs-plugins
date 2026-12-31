"""SimpleX Chat plugin registration: the ``PlatformEntry`` kwargs and ``register``."""

import importlib
import importlib.machinery
import logging
from typing import Any

# Relative import: the loader runs this package as ``hermes_plugins.<slug>``, so the registry and the standalone
# sender share one adapter module.
from .adapter import (
    MAX_MESSAGE_LENGTH, SimplexAdapter, _env_enablement, _standalone_send, check_requirements, interactive_setup,
    is_connected, validate_config,
)

logger = logging.getLogger(__name__)

# System-prompt platform hint (PlatformEntry.platform_hint); cached-prompt bytes, keep stable.
_PLATFORM_HINT = (
    "You are chatting via SimpleX Chat, a private decentralised "
    "messenger. Contacts are identified by opaque internal IDs, "
    "not phone numbers or usernames. SimpleX supports standard "
    "markdown formatting. There is no typing indicator and no "
    "hard message length limit, but keep responses conversational. "
    "You can attach native images, voice notes, and arbitrary "
    "files; the adapter handles MEDIA:<path> tags by sending them "
    "as inline voice notes (audio extensions) or documents."
)


def platform_kwargs() -> dict[str, Any]:
    return dict(
        name="simplex", label="SimpleX Chat", adapter_factory=SimplexAdapter, check_fn=check_requirements,
        validate_config=validate_config, is_connected=is_connected, required_env=["SIMPLEX_WS_URL"],
        install_hint="websockets is missing: reinstall the plugin (hermes plugins update simplex)",
        setup_fn=interactive_setup, env_enablement_fn=_env_enablement, cron_deliver_env_var="SIMPLEX_HOME_CHANNEL",
        standalone_sender_fn=_standalone_send, allowed_users_env="SIMPLEX_ALLOWED_USERS",
        allow_all_env="SIMPLEX_ALLOW_ALL_USERS", max_message_length=MAX_MESSAGE_LENGTH, emoji="🔒",
        pii_safe=True,  # SimpleX uses opaque contact IDs only: nothing to redact
        allow_update_command=True, platform_hint=_PLATFORM_HINT, display_tier="low",  # replies are not streamed
        dashboard_description="Talk to Hermes over SimpleX Chat via a local simplex-chat daemon.",
        docs_url="https://hermes-agent.nousresearch.com/docs/user-guide/messaging/simplex",
    )


def core_ships_simplex() -> bool:
    """True on a Hermes core that still bundles SimpleX Chat (``plugins/platforms/simplex``).

    Looks only inside the imported package's own ``__path__``: a plain ``find_spec`` also consults meta-path
    finders (e.g. an editable install of a different checkout) and can report a module the running core
    does not have."""
    try:
        search = list(getattr(importlib.import_module("plugins.platforms"), "__path__", None) or ())
    except ImportError:
        return False
    spec = importlib.machinery.PathFinder.find_spec("plugins.platforms.simplex", search) if search else None
    # ``origin`` is None for a namespace match: a directory left behind holding only ``__pycache__``
    # after an update deleted the bundled files is not a core that ships SimpleX Chat.
    return spec is not None and spec.origin is not None


def register(ctx) -> None:
    """Plugin entry point, called by the Hermes plugin loader."""
    if core_ships_simplex():
        # Registering on top of the built-in would replace core's adapter.
        logger.info("simplex: this Hermes core still ships SimpleX Chat built in; the plugin stays inactive until core drops it")
        return
    ctx.register_platform(**platform_kwargs())
