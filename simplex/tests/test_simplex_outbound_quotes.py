"""Answers that quote the message they belong to."""

import contextlib
import json

import pytest

from fake_daemon import FakeDaemon, composed_text, wait_for
from gateway.config import PlatformConfig
from simplex_plugin.adapter import SimplexAdapter

LONG = "\n".join("a" * 99 for _ in range(200))


@contextlib.asynccontextmanager
async def connected(daemon, mode="first"):
    adapter = SimplexAdapter(PlatformConfig(enabled=True, reply_to_mode=mode, extra={"ws_url": daemon.url}))
    adapter._is_sender_authorized = lambda *_args, **_kwargs: True
    adapter._text_batch_delay_seconds = adapter._text_batch_split_delay_seconds = 0.01
    assert await adapter.connect()
    try:
        yield adapter
    finally:
        await adapter.disconnect()


def quotes(daemon):
    return [json.loads(cmd.split(" json ", 1)[1])[0].get("quotedItemId")
            for cmd in daemon.commands if cmd.startswith("/_send ")]


@pytest.mark.asyncio
async def test_an_answer_quotes_the_message_it_answers():
    async with FakeDaemon() as daemon, connected(daemon) as adapter:
        events = []

        async def answer(event):
            events.append(event)
            return "pong"
        adapter.set_message_handler(answer)
        await daemon.emit({"type": "newChatItems", "chatItems": [{
            "chatInfo": {"type": "direct", "contact": {"contactId": 4, "localDisplayName": "someone"}},
            "chatItem": {"chatDir": {"type": "directRcv"}, "meta": {"itemId": 12},
                         "content": {"type": "rcvMsgContent", "msgContent": {"type": "text", "text": "ping"}}}}]})
        await wait_for(lambda: quotes(daemon), timeout=10)
    assert quotes(daemon) == [12]
    assert events[0].message_id is None  # see _handle_chat_item


@pytest.mark.asyncio
@pytest.mark.parametrize("mode, expected", [("first", [12, None, None]), ("all", [12, 12, 12]), ("off", [None, None, None])])
async def test_which_parts_of_a_long_answer_quote(mode, expected):
    async with FakeDaemon() as daemon, connected(daemon, mode) as adapter:
        assert (await adapter.send("4", LONG, reply_to="12")).success
    assert quotes(daemon) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["short", LONG], ids=["one-part", "three-parts"])
@pytest.mark.parametrize("error", [
    {"type": "error", "errorType": {"type": "invalidQuote"}},
    {"type": "errorStore", "storeError": {"type": "chatItemNotFound", "itemId": 12}}], ids=["invalid", "deleted"])
async def test_an_answer_to_a_deleted_message_arrives_without_the_quote(text, error):
    def refuse_quote(cmd):
        return {"type": "chatCmdError", "chatError": error} if "quotedItemId" in cmd else daemon.accept(cmd)

    async with FakeDaemon(reply=refuse_quote) as daemon, connected(daemon) as adapter:
        assert (await adapter.send("4", text, reply_to="12")).success
    assert quotes(daemon)[:2] == [12, None] and 12 not in quotes(daemon)[1:]
    arrived = [composed_text(cmd) for cmd in daemon.commands if "quotedItemId" not in cmd]
    assert "".join(arrived).count("a") == text.count("a")
    assert arrived[0] == composed_text(daemon.commands[0])  # still the first part


@pytest.mark.asyncio
async def test_another_refusal_is_not_repeated():
    refusal = {"type": "chatCmdError", "chatError": {"type": "errorStore", "storeError": {"type": "contactNotFound"}}}
    async with FakeDaemon(reply=lambda cmd: refusal) as daemon, connected(daemon) as adapter:
        assert not (await adapter.send("4", LONG, reply_to="12")).success
    assert quotes(daemon) == [12]


@pytest.mark.asyncio
@pytest.mark.parametrize("reply_to", [None, "", "unknown"])
async def test_no_quote_without_an_item_id(reply_to):
    async with FakeDaemon() as daemon, connected(daemon) as adapter:
        assert (await adapter.send("4", "hello", reply_to=reply_to)).success
    assert quotes(daemon) == [None]
