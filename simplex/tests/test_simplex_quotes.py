"""Replies made with SimpleX's own "reply" keep the message they answer."""

import pytest

from gateway.config import Platform, PlatformConfig
from simplex_plugin.adapter import SimplexAdapter


def _reply(text, *, quoted, item_id, by):
    return {
        "chatInfo": {"type": "direct", "contact": {"contactId": 4, "localDisplayName": "alice"}},
        "chatItem": {"chatDir": {"type": "directRcv"}, "meta": {"itemTs": "2026-01-01T00:00:00Z"},
                     "content": {"type": "rcvMsgContent", "msgContent": {"type": "text", "text": text}},
                     "quotedItem": {"chatDir": {"type": by}, "itemId": item_id, "sentAt": "2026-01-01T00:00:00Z",
                                    "content": {"type": "text", "text": quoted}}},
    }


@pytest.mark.asyncio
async def test_the_agent_sees_which_message_a_reply_answers():
    from gateway.run import GatewayRunner

    adapter = SimplexAdapter(PlatformConfig(enabled=True, extra={"ws_url": "ws://127.0.0.1:1"}))
    events = []

    async def capture(event):
        events.append(event)
    adapter.handle_message = capture
    await adapter._handle_chat_item(_reply("yes to this", quoted="Deploy A?", item_id=11, by="directSnd"))
    await adapter._handle_chat_item(_reply("no to this", quoted="Deploy B?", item_id=12, by="directRcv"))
    while adapter._pending_text_batches:
        for key in list(adapter._pending_text_batches):
            await adapter._flush_text_batch_now(key)

    first, second = events  # answers to different messages stay two inputs
    assert (first.reply_to_message_id, first.reply_to_text, first.reply_to_is_own_message) == ("11", "Deploy A?", True)
    assert (second.reply_to_author_id, second.reply_to_is_own_message) == ("4", False)
    prompt = GatewayRunner._prepend_inbound_reply_context(first, first.source, first.text)
    assert "Deploy A?" in prompt and prompt.endswith("yes to this")
    assert first.source.platform == Platform("simplex")
    await adapter.disconnect()
