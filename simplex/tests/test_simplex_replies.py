"""What a send reports back, and how a reply reaches the chat."""

import contextlib
from types import SimpleNamespace

import pytest

from fake_daemon import FakeDaemon, composed_text
from gateway.config import PlatformConfig
from simplex_plugin.adapter import SimplexAdapter


@contextlib.asynccontextmanager
async def connected(daemon, **extra):
    adapter = SimplexAdapter(PlatformConfig(enabled=True, extra={"ws_url": daemon.url, **extra}))
    assert await adapter.connect()
    try:
        yield adapter
    finally:
        await adapter.disconnect()


def texts(daemon):
    return [composed_text(cmd) for cmd in daemon.commands if cmd.startswith("/_send ")]


def test_replies_are_not_streamed_into_a_chat_that_cannot_edit():
    from gateway.run import GatewayRunner

    adapter = SimplexAdapter(PlatformConfig(enabled=True, extra={"ws_url": "ws://127.0.0.1:1"}))
    source = adapter.build_source(chat_id="4", user_id="4")
    with pytest.raises(RuntimeError, match="skip streaming"):
        object.__new__(GatewayRunner)._build_stream_consumer_config(
            source, SimpleNamespace(cursor="|"), adapter, on_missing_cursor="raise")


@pytest.mark.plugin_registry
def test_tool_steps_do_not_each_become_a_message():
    from gateway.display_config import resolve_display_setting

    assert resolve_display_setting({}, "simplex", "tool_progress") == "off"
    assert resolve_display_setting({"display": {"platforms": {"simplex": {"tool_progress": "all"}}}},
                                   "simplex", "tool_progress") == "all"


@pytest.mark.asyncio
async def test_a_lost_or_refused_message_is_not_reported_as_sent():
    def refuse(cmd):
        error = {"type": "errorStore", "storeError": {"type": "contactNotFound", "contactId": 5}}
        return {"type": "chatCmdError", "chatError": error} if cmd.startswith("/_send @5 ") else None

    async with FakeDaemon(reply=refuse) as daemon, connected(daemon) as adapter:
        refused = await adapter.send("5", "hello")
        assert not refused.success and "contactNotFound" in refused.error
        await adapter._ws.close()
        adapter._ws = None
        lost = await adapter.send("4", "hello")
        assert not lost.success and lost.retryable


@pytest.mark.asyncio
async def test_a_sent_message_carries_the_daemons_item_id():
    async with FakeDaemon() as daemon, connected(daemon) as adapter:
        assert (await adapter.send("4", "one")).message_id == "101"
        assert (await adapter.send("4", "two")).message_id == "102"
