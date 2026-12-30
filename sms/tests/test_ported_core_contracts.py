"""Contracts hermes-agent's shared suites pinned for the bundled SMS adapter, ported with it."""

import asyncio
import json
from types import SimpleNamespace
from urllib.parse import unquote

import pytest

import agent.secret_scope as ss
from gateway.config import PlatformConfig


def _send(monkeypatch):
    from sms_plugin import adapter as sms

    secrets = {"TWILIO_ACCOUNT_SID": "AC1", "TWILIO_PHONE_NUMBER": "+15550000000", "TWILIO_AUTH_TOKEN": "t"}
    monkeypatch.setattr(sms, "_get_scoped_secret", lambda key, default="": secrets.get(key, default))
    # Never the real Twilio, whatever the proxy settings do.
    monkeypatch.setattr(sms, "TWILIO_API_BASE", "http://twilio.invalid/2010-04-01/Accounts")
    return sms._standalone_send(SimpleNamespace(api_key="t"), "+15550000001", "hi")


PASSWORD = "qzxqzxqzx"


def _leaks(text):
    return PASSWORD in text or PASSWORD in unquote(text)


@pytest.mark.parametrize("shape", ["http://bob:{pw}@127.0.0.1:1", "http://127.0.0.1:1/{pw}", "socks5://bob:{pw}@127.0.0.1:1"])
def test_a_failed_send_never_carries_the_proxy_secret(monkeypatch, shape):
    for name in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "https_proxy", "http_proxy", "all_proxy"):
        monkeypatch.setenv(name, shape.format(pw=PASSWORD))
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    result = asyncio.run(asyncio.wait_for(_send(monkeypatch), 30))
    assert result.get("error") and not _leaks(json.dumps(result)), result


def test_webhook_listener_settings_are_profile_scoped(monkeypatch):
    from sms_plugin.adapter import SmsAdapter

    for k, v in {"TWILIO_ACCOUNT_SID": "AC0", "TWILIO_AUTH_TOKEN": "tok", "TWILIO_PHONE_NUMBER": "+1",
                 "SMS_WEBHOOK_PORT": "18039", "SMS_WEBHOOK_HOST": "default-host", "SMS_WEBHOOK_URL": "http://d/"}.items():
        monkeypatch.setenv(k, v)
    ss.set_multiplex_active(True)
    token = ss.set_secret_scope({"TWILIO_ACCOUNT_SID": "AC1", "TWILIO_AUTH_TOKEN": "tok2", "TWILIO_PHONE_NUMBER": "+2",
                                 "SMS_WEBHOOK_PORT": "18139", "SMS_WEBHOOK_HOST": "secondary-host",
                                 "SMS_WEBHOOK_URL": "http://s/"})
    try:
        adapter = SmsAdapter(PlatformConfig(enabled=True))
    finally:
        ss.reset_secret_scope(token)
        ss.set_multiplex_active(False)
    assert (adapter._webhook_port, adapter._webhook_host, adapter._webhook_url) == (18139, "secondary-host", "http://s/")


@pytest.mark.plugin_registry
def test_the_messaging_card_asks_for_the_phone_number_and_offers_the_webhook_url():
    from gateway.platform_registry import platform_registry
    from hermes_cli.web_server_messaging import _build_catalog_entry

    card = _build_catalog_entry("sms", platform_registry.get("sms"))
    assert {"TWILIO_PHONE_NUMBER", "SMS_WEBHOOK_URL"} <= set(card["env_vars"])
    # SMS_INSECURE_NO_SIGNATURE setups have no URL, so leaving it empty must stay saveable.
    assert "TWILIO_PHONE_NUMBER" in card["required_env"] and "SMS_WEBHOOK_URL" not in card["required_env"]
