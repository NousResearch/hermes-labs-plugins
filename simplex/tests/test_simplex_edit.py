"""Updating a message the bot already sent."""

import contextlib
import json

import pytest

import simplex_plugin.adapter as _simplex
from fake_daemon import FakeDaemon
from gateway.config import PlatformConfig
from simplex_plugin.adapter import SimplexAdapter


@contextlib.asynccontextmanager
async def connected(daemon):
    adapter = SimplexAdapter(PlatformConfig(enabled=True, extra={"ws_url": daemon.url}))
    assert await adapter.connect()
    try:
        yield adapter
    finally:
        await adapter.disconnect()


@pytest.mark.asyncio
@pytest.mark.parametrize("chat_id, target", [("4", "@4"), ("group:7", "#7")])
@pytest.mark.parametrize("answer", ["chatItemUpdated", "chatItemNotChanged"])
async def test_a_status_message_is_updated_in_place(chat_id, target, answer):
    async with FakeDaemon(reply=lambda cmd: {"type": answer}) as daemon, connected(daemon) as adapter:
        result = await adapter.edit_message(chat_id, "101", 'still "working"\n…')
    assert result.success and result.message_id == "101"
    [command] = daemon.commands
    head, body = command.split(" json ", 1)
    assert head == f"/_update item {target} 101"
    assert json.loads(body) == {"msgContent": {"type": "text", "text": 'still "working"\n…'}, "mentions": {}}


@pytest.mark.asyncio
async def test_a_refused_edit_is_reported_and_an_unanswered_one_is_not_sent_again(monkeypatch):
    monkeypatch.setattr(_simplex, "_SEND_REPLY_SECONDS", 0.1)
    refusal = {"type": "chatCmdError", "chatError": {"type": "error", "errorType": {"type": "invalidChatItemUpdate"}}}

    async with FakeDaemon(reply=lambda cmd: refusal if " 101 " in cmd else None) as daemon, connected(daemon) as adapter:
        refused = await adapter.edit_message("4", "101", "x")
        assert not refused.success and "invalidChatItemUpdate" in refused.error
        assert (await adapter.edit_message("4", "102", "x")).success


@pytest.mark.asyncio
async def test_an_edit_that_cannot_be_written_fails():
    adapter = SimplexAdapter(PlatformConfig(enabled=True, extra={"ws_url": "ws://127.0.0.1:1"}))
    assert (await adapter.edit_message("4", "101", "x")).retryable
    for message_id, text in (("abc", "x"), ("101", "")):
        assert not (await adapter.edit_message("4", message_id, text)).success


@pytest.mark.asyncio
async def test_a_text_too_long_for_one_message_is_left_to_a_new_send():
    async with FakeDaemon(reply=lambda cmd: {"type": "chatItemUpdated"}) as daemon, connected(daemon) as adapter:
        assert (await adapter.edit_message("4", "101", "a" * 8000)).success
        assert not (await adapter.edit_message("4", "101", "語" * 9000)).success
    assert len(daemon.commands) == 1  # nothing was cut off
