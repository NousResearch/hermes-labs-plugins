"""Outbound SMS against a stand-in for the Twilio REST API on 127.0.0.1."""

import contextlib

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from gateway.config import PlatformConfig


@contextlib.asynccontextmanager
async def twilio(monkeypatch, status=201, **env):
    """Yields the list of forms Twilio received."""
    import sms_plugin.adapter as sms

    forms = []

    async def messages(request):
        forms.append(dict(await request.post()))
        return web.json_response({"sid": f"SM{len(forms)}"}, status=status)
    app = web.Application()
    app.router.add_post("/{account}/Messages.json", messages)
    for name, value in {"TWILIO_ACCOUNT_SID": "AC1", "TWILIO_AUTH_TOKEN": "tok", "TWILIO_PHONE_NUMBER": "+15550000000",
                        **env}.items():
        monkeypatch.setenv(name, value)
    for name in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "https_proxy", "http_proxy", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    async with TestServer(app) as server:
        monkeypatch.setattr(sms, "TWILIO_API_BASE", str(server.make_url("")).rstrip("/"))
        yield forms


async def send_both_ways(text):
    """Once as the running gateway, once as ``hermes send`` / cron."""
    from sms_plugin.adapter import SmsAdapter, _standalone_send

    assert (await SmsAdapter(PlatformConfig(enabled=True)).send("+15550000001", text)).success
    assert (await _standalone_send(PlatformConfig(enabled=True), "+15550000001", text))["success"]


@pytest.mark.asyncio
@pytest.mark.parametrize("env, sender", [
    ({"TWILIO_MESSAGING_SERVICE_SID": "MG1"}, {"MessagingServiceSid": "MG1"}),
    ({}, {"From": "+15550000000"}),
], ids=["service", "number"])
async def test_a_messaging_service_replaces_the_bare_number(monkeypatch, env, sender):
    async with twilio(monkeypatch, **env) as forms:
        await send_both_ways("hi")
    assert forms == [{**sender, "To": "+15550000001", "Body": "hi"}] * 2


@pytest.mark.asyncio
async def test_a_link_keeps_its_address(monkeypatch):
    async with twilio(monkeypatch) as forms:
        await send_both_ways("**Pay** [here](https://pay.example/i/42)")
    assert [form["Body"] for form in forms] == ["Pay here\nhttps://pay.example/i/42"] * 2


def test_a_mistyped_webhook_port_does_not_keep_sms_from_starting(monkeypatch):
    from sms_plugin.adapter import DEFAULT_WEBHOOK_PORT, SmsAdapter

    for value, port in (("8080/tcp", DEFAULT_WEBHOOK_PORT), ("3000", 3000)):
        monkeypatch.setenv("SMS_WEBHOOK_PORT", value)
        assert SmsAdapter(PlatformConfig(enabled=True))._webhook_port == port


def test_replies_are_not_streamed_into_texts_that_cannot_be_edited():
    from sms_plugin.adapter import SmsAdapter

    assert SmsAdapter.SUPPORTS_MESSAGE_EDITING is False  # what core asks before it streams a reply


@pytest.mark.asyncio
async def test_a_text_twilio_refused_is_reported_as_not_delivered(monkeypatch):
    from gateway.platforms import helpers

    if not hasattr(helpers, "failed_send"):
        pytest.skip("this core does not repeat a failed text")
    from sms_plugin.adapter import SmsAdapter

    async with twilio(monkeypatch, status=503):
        result = await SmsAdapter(PlatformConfig(enabled=True)).send("+15550000001", "hi")
    assert not result.success and result.raw_response["never_landed"]
