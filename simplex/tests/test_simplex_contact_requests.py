"""Contact requests: accepting one opens a contact, never access to the agent."""

import pytest

from fake_daemon import FakeDaemon, wait_for
from gateway.config import GatewayConfig, Platform, PlatformConfig

OWNER, STRANGER = 4, 9
REQUEST = {"type": "receivedContactRequest", "contactRequest": {"contactRequestId": 31}}


def _message(contact_id, text):
    return {"type": "newChatItems", "chatItems": [{
        "chatInfo": {"type": "direct", "contact": {"contactId": contact_id, "localDisplayName": "someone"}},
        "chatItem": {"chatDir": {"type": "directRcv"}, "meta": {"itemTs": "2026-01-01T00:00:00Z"},
                     "content": {"type": "rcvMsgContent", "msgContent": {"type": "text", "text": text}}}}]}


@pytest.fixture
def connected(tmp_path, monkeypatch):
    """An adapter for a daemon URL, with the gateway's real authorization check behind it."""
    from gateway.pairing import PairingStore
    from gateway.run import GatewayRunner
    from simplex_plugin.adapter import SimplexAdapter

    for key in ("GATEWAY_ALLOWED_USERS", "GATEWAY_ALLOW_ALL_USERS"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("SIMPLEX_ALLOWED_USERS", str(OWNER))
    monkeypatch.setenv("HERMES_SIMPLEX_TEXT_BATCH_DELAY", "0")
    monkeypatch.setattr("gateway.pairing.PAIRING_DIR", tmp_path / "pairing")

    def make(url, **extra):
        platform = Platform("simplex")
        adapter = SimplexAdapter(PlatformConfig(enabled=True, extra={"ws_url": url, **extra}))
        adapter.events = []

        async def capture(event):
            adapter.events.append(event)
        adapter.handle_message = capture
        runner = object.__new__(GatewayRunner)
        runner.config = GatewayConfig(platforms={platform: adapter.config})
        runner.adapters = {platform: adapter}
        runner.pairing_store = PairingStore()
        adapter.set_authorization_check(runner._make_adapter_auth_check(platform))
        return adapter
    return make


@pytest.mark.asyncio
async def test_contact_request_is_accepted_without_letting_the_contact_in(connected):
    async with FakeDaemon() as daemon:
        adapter = connected(daemon.url)
        assert await adapter.connect()
        try:
            await wait_for(lambda: adapter._ws is not None)
            await daemon.emit(REQUEST)
            assert await daemon.saw(lambda cmd: "accept" in cmd) == "/_accept 31"
            # The reader goes on at once instead of waiting for a reply only it could read.
            await daemon.emit(_message(STRANGER, "hello"))
            await wait_for(lambda: adapter.events, timeout=3)
            assert adapter._is_sender_authorized(str(STRANGER), "dm", str(STRANGER)) is not True
            assert adapter._is_sender_authorized(str(OWNER), "dm", str(OWNER)) is True
        finally:
            await adapter.disconnect()


@pytest.mark.asyncio
async def test_contact_request_is_left_alone_when_auto_accept_is_off(connected):
    async with FakeDaemon() as daemon:
        adapter = connected(daemon.url, auto_accept=False)
        assert await adapter.connect()
        try:
            await wait_for(lambda: adapter._ws is not None)
            await daemon.emit(REQUEST)
            await daemon.emit(_message(OWNER, "hello"))
            await wait_for(lambda: adapter.events)  # the request before it has been read
            assert daemon.commands == []
        finally:
            await adapter.disconnect()
