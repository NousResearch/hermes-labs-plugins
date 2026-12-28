"""sms: SMS (Twilio) gateway platform for Hermes Agent (Hermes Labs plugin).

Formerly built into hermes-agent core (``plugins/platforms/sms``). Everything a migrated install relies on is
unchanged: platform name ``sms``, the ``TWILIO_*`` / ``SMS_*`` env vars and the ``platforms.sms`` config keys.

``register()`` does nothing on a core that still bundles SMS (Twilio).
"""

from .register import register

__all__ = ["register"]
