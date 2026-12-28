"""SMS (Twilio) env -> gateway config bridge (``PlatformEntry.env_enablement_fn``).

Core carried this as ``gateway.platform_env.EnvCred`` / ``home_step`` rows. Those need a ``Platform`` member at import
time, which a plugin platform only has once it is registered, so the plugin seeds the home channel through the public
``env_enablement_fn`` seam. The Twilio credentials are read from the profile's env by the adapter and the sender.
"""

from gateway.platforms._shared import get_scoped_secret, seed_extra_from_env

ENV_ENABLE_CREDENTIALS = ("TWILIO_ACCOUNT_SID",)


def env_enablement() -> dict:
    """The home channel (``SMS_HOME_CHANNEL`` + ``_NAME``) for cron ``deliver=sms``, once Twilio is configured."""
    if not get_scoped_secret("TWILIO_ACCOUNT_SID", ""):
        return {}
    return seed_extra_from_env((), home_env="SMS_HOME_CHANNEL")


# Authorization env names (``PlatformEntry`` fields).
AUTHZ = {
    "allowed_users_env": "SMS_ALLOWED_USERS",
    "allow_all_env": "SMS_ALLOW_ALL_USERS",
    "allowlist_suppresses_pairing": True,
}
