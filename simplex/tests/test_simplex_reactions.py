"""The reactions that show the agent is working on a message."""

import json

import pytest

from fake_daemon import FakeDaemon, wait_for
from gateway.config import PlatformConfig
from gateway.platforms.event import MessageEvent, ProcessingOutcome
from simplex_plugin.adapter import SimplexAdapter

DIRECT = {"type": "direct", "contact": {"contactId": 4}}
GROUP = {"type": "group", "groupInfo": {"groupId": 7}}


async def reactions(chat_info, outcome, *, authorized=True, item_id=12, **extra):
    """The reaction commands the daemon got for one turn, as (target, item, on/off, emoji)."""
    # The stand-in answers no reaction, so a turn that waited for one would run into the test's time limit.
    async with FakeDaemon() as daemon:
        adapter = SimplexAdapter(PlatformConfig(
            enabled=True, extra={"ws_url": daemon.url, "group_allowed": "7", **extra}))
        adapter._is_sender_authorized = lambda *_args, **_kwargs: authorized
        assert await adapter.connect()
        try:
            item = {"chatInfo": chat_info, "chatItem": {"meta": {"itemId": item_id}, "chatDir": {"groupMember": {"memberId": "m"}}}}
            chat_id = "group:7" if chat_info is GROUP else "4"
            event = MessageEvent(text="hi", raw_message=item, source=adapter.build_source(chat_id=chat_id, user_id="4"))
            await adapter.on_processing_start(event)
            await adapter.on_processing_complete(event, outcome)
            assert (await adapter.send(chat_id, "done")).success  # the daemon has read everything before this
            assert not adapter._pending_responses
        finally:
            await adapter.disconnect()
    parts = [cmd.split(" ", 4) for cmd in daemon.commands if cmd.startswith("/_reaction ")]
    return [(target, item, state, json.loads(body)["emoji"]) for _, target, item, state, body in parts]


@pytest.mark.asyncio
@pytest.mark.parametrize("chat_info, target", [(DIRECT, "@4"), (GROUP, "#7")], ids=["direct", "group"])
@pytest.mark.parametrize("outcome, final", [
    (ProcessingOutcome.SUCCESS, "✅"), (ProcessingOutcome.FAILURE, "👎"), (ProcessingOutcome.CANCELLED, None)])
async def test_a_turn_is_acknowledged_and_then_marked_with_its_outcome(chat_info, target, outcome, final):
    expected = [(target, "12", "on", "👍"), (target, "12", "off", "👍")]
    if final:
        expected.append((target, "12", "on", final))
    assert await reactions(chat_info, outcome) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("options", [
    {"reactions": False}, {"reactions": "off"}, {"authorized": False}, {"item_id": None}],
    ids=["false", "off", "stranger", "no-item-id"])
async def test_no_reaction_when_switched_off_or_not_possible(options):
    assert await reactions(DIRECT, ProcessingOutcome.SUCCESS, **options) == []


@pytest.mark.asyncio
async def test_a_wake_without_a_message_gets_no_reaction():
    adapter = SimplexAdapter(PlatformConfig(enabled=True, extra={"ws_url": "ws://127.0.0.1:1"}))
    event = MessageEvent(text="tick", source=adapter.build_source(chat_id="4", user_id="4"))
    await adapter.on_processing_start(event)
    await adapter.on_processing_complete(event, ProcessingOutcome.SUCCESS)


@pytest.mark.asyncio
async def test_a_real_turn_reacts_to_the_message_it_answers():
    async with FakeDaemon() as daemon:
        adapter = SimplexAdapter(PlatformConfig(enabled=True, extra={"ws_url": daemon.url}))
        adapter._is_sender_authorized = lambda *_args, **_kwargs: True
        adapter._text_batch_delay_seconds = adapter._text_batch_split_delay_seconds = 0.01

        async def answer(_event):
            return "pong"
        adapter.set_message_handler(answer)
        assert await adapter.connect()
        try:
            await daemon.emit({"type": "newChatItems", "chatItems": [{
                "chatInfo": DIRECT,
                "chatItem": {"chatDir": {"type": "directRcv"}, "meta": {"itemId": 12},
                             "content": {"type": "rcvMsgContent", "msgContent": {"type": "text", "text": "ping"}}}}]})
            await wait_for(lambda: len(daemon.commands) >= 4, timeout=10)
        finally:
            await adapter.disconnect()
    assert [cmd.split(" ")[0:4:3] if cmd.startswith("/_reaction") else "reply" for cmd in daemon.commands] == [
        ["/_reaction", "on"], "reply", ["/_reaction", "off"], ["/_reaction", "on"]]
