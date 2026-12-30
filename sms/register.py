"""SMS (Twilio) plugin registration: the ``PlatformEntry`` kwargs and ``register``."""

import importlib
import importlib.machinery
import logging
import re
from typing import Any

from gateway.platforms.send_targets import StandaloneSendPolicy, regex_stripped_parser

# Relative imports: the loader runs this package as ``hermes_plugins.<slug>``, so the registry and the standalone
# sender share one adapter module.
from . import gateway_env
from .adapter import (
    DEFAULT_WEBHOOK_PORT, MAX_SMS_LENGTH, PLATFORM_NAME, SmsAdapter, _is_connected, _standalone_send,
    check_sms_requirements,
)

logger = logging.getLogger(__name__)

# System-prompt platform hint (PlatformEntry.platform_hint); cached-prompt bytes, keep stable.
_PLATFORM_HINT = (
    "You are communicating via SMS. Keep responses concise and use plain text only — no markdown, no "
    "formatting. SMS messages are limited to ~1600 characters, so be brief and direct."
)
# ``sms:+15551234567`` is an explicit recipient (the '+' is kept); bare digits fall to core's numeric rule.
_E164_TARGET_RE = re.compile(r"\s*\+\d{7,15}\s*")


def platform_kwargs() -> dict[str, Any]:
    return dict(
        name=PLATFORM_NAME, label="SMS (Twilio)", adapter_factory=SmsAdapter, check_fn=check_sms_requirements,
        is_connected=_is_connected,
        required_env=["TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_PHONE_NUMBER"],
        install_hint="aiohttp is missing: reinstall the plugin (hermes plugins update sms)",
        cron_deliver_env_var="SMS_HOME_CHANNEL", standalone_sender_fn=_standalone_send,
        standalone_send=StandaloneSendPolicy(text_direct=True),
        target_ref_syntax_fn=regex_stripped_parser(_E164_TARGET_RE),
        max_message_length=MAX_SMS_LENGTH, pii_safe=True, emoji="📱", allow_update_command=True,
        platform_hint=_PLATFORM_HINT, display_tier="minimal",
        # ``(extra key, default)`` of the host TCP port the webhook binds, for core's port-collision checks.
        listen_port=("webhook_port", DEFAULT_WEBHOOK_PORT),
        dashboard_description="Send and receive text messages via Twilio.",
        docs_url="https://www.twilio.com/console",
        dashboard_env_vars=("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_PHONE_NUMBER", "SMS_WEBHOOK_URL"),
        # The phone number is always fatal, so the card asks for it; the webhook URL is only fatal
        # without SMS_INSECURE_NO_SIGNATURE, so leaving it empty must stay saveable.
        dashboard_required_env=("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_PHONE_NUMBER"),
        env_enablement_fn=gateway_env.env_enablement,
        env_enable_credentials=gateway_env.ENV_ENABLE_CREDENTIALS, **gateway_env.AUTHZ,
    )


def core_ships_sms() -> bool:
    """True on a Hermes core that still bundles SMS (``plugins/platforms/sms``).

    Looks only inside the imported package's own ``__path__``: a plain ``find_spec`` also consults meta-path
    finders (e.g. an editable install of a different checkout) and can report a module the running core
    does not have."""
    try:
        search = list(getattr(importlib.import_module("plugins.platforms"), "__path__", None) or ())
    except ImportError:
        return False
    spec = importlib.machinery.PathFinder.find_spec("plugins.platforms.sms", search) if search else None
    # ``origin`` is None for a namespace match: a directory left behind holding only ``__pycache__``
    # after an update deleted the bundled files is not a core that ships SMS.
    return spec is not None and spec.origin is not None


def register(ctx) -> None:
    """Plugin entry point, called by the Hermes plugin loader."""
    if core_ships_sms():
        # Registering on top of the built-in would replace core's adapter.
        logger.info("sms: this Hermes core still ships SMS built in; the plugin stays inactive until core drops it")
        return
    ctx.register_platform(**platform_kwargs())
