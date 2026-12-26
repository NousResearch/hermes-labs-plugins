"""Group reply notifications, from a Stream callback to the outbound webhook."""

import os
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from dingtalk_plugin.adapter import DingTalkAdapter
from gateway.config import PlatformConfig

ChatbotMessage = pytest.importorskip("dingtalk_stream").ChatbotMessage


def _adapter(**extra):
    adapter = DingTalkAdapter(PlatformConfig(enabled=True, extra=extra))
    adapter.handle_message = AsyncMock()
    adapter._http_client = AsyncMock(spec=httpx.AsyncClient)
    adapter._http_client.post.return_value = httpx.Response(200, json={"errcode": 0})
    return adapter


async def _receive(adapter, msg_id, sender, **fields):
    message = ChatbotMessage.from_dict({
        "conversationId": "group", "conversationType": "2", "msgId": msg_id,
        "senderStaffId": sender, "senderId": "opaque-id", "chatbotUserId": "bot",
        "msgtype": "text", "text": {"content": "Can we meet on Friday?"},
        "sessionWebhook": "https://oapi.dingtalk.com/robot/sendBySession",
        **fields,
    })
    await adapter._on_message(message)
    event = adapter.handle_message.await_args.args[0]
    assert event.message_id == msg_id
    return event.message_id


async def _send(adapter, reply_to=None, content="**Yes**"):
    result = await adapter.send("group", content, reply_to=reply_to)
    assert result.success
    return adapter._http_client.post.await_args.kwargs["json"]


async def test_group_replies_follow_the_original_question_even_when_answers_overlap(monkeypatch):
    monkeypatch.setenv("DINGTALK_AT_SENDER", "true")
    adapter = _adapter()
    first = await _receive(adapter, "first", "alice")
    second = await _receive(adapter, "second", "bob")

    for anchor, sender in [(first, "alice"), (second, "bob")]:
        payload = await _send(adapter, anchor)
        assert payload["at"] == {"atUserIds": [sender], "isAtAll": False}
        assert payload["markdown"]["text"] == f"@{sender}\n\n**Yes**"


@pytest.mark.parametrize(("sender", "mentioned", "expected"), [
    ("false", "false", []),
    ("false", "true", []),
    ("true", "false", ["alice"]),
    ("true", "true", ["alice", "bob", "carol"]),
])
async def test_group_reply_options(monkeypatch, sender, mentioned, expected):
    monkeypatch.setenv("DINGTALK_AT_SENDER", sender)
    monkeypatch.setenv("DINGTALK_AT_MENTIONED", mentioned)
    adapter = _adapter()
    anchor = await _receive(adapter, "question", "alice", atUsers=[
        {"dingtalkId": "bot", "staffId": "robot-staff"},
        {"staffId": "bob"}, {"staffId": "alice"}, {"staffId": "bob"},
        {"dingtalkId": "no-staff-id"}, {"staffId": " "}, {"staffId": ["invalid"]},
        {"staffId": "bot"}, {"staffId": "carol"},
    ])
    payload = await _send(adapter, anchor)
    if expected:
        assert payload["at"] == {"atUserIds": expected, "isAtAll": False}
        prefix = "@alice" if len(expected) == 1 else "@alice @bob @carol"
        assert payload["markdown"]["text"] == f"{prefix}\n\n**Yes**"
    else:
        assert "at" not in payload
        assert payload["markdown"]["text"] == "**Yes**"


async def test_mentions_are_opt_in_and_only_sent_once_per_group_answer():
    adapter = _adapter()
    default = await _receive(adapter, "default", "alice")
    assert "at" not in await _send(adapter, default)

    adapter = _adapter(at_sender=True, at_mentioned=True)
    dm = await _receive(adapter, "dm", "alice", conversationType="1")
    assert "at" not in await _send(adapter, dm)
    missing = await _receive(adapter, "missing", "", atUsers=[{"dingtalkId": "bot"}])
    assert "at" not in await _send(adapter, missing)

    anchor = await _receive(adapter, "question", "alice")
    assert "at" not in await _send(adapter)  # progress
    assert "at" not in await _send(adapter, "unknown")
    assert (await _send(adapter, anchor))["at"]["atUserIds"] == ["alice"]
    assert "at" not in await _send(adapter, anchor)  # follow-up chunk


async def test_failed_delivery_keeps_recipients_for_retry():
    adapter = _adapter(at_sender=True)
    anchor = await _receive(adapter, "question", "alice")
    adapter._http_client.post.side_effect = [httpx.Response(503), httpx.Response(200)]
    assert not (await adapter.send("group", "Answer", reply_to=anchor)).success
    await _receive(adapter, "next", "bob")
    assert (await _send(adapter, anchor))["at"]["atUserIds"] == ["alice"]


async def test_mentions_respect_the_recipient_and_markdown_limits():
    adapter = _adapter(at_sender=True, at_mentioned=True)
    users = [{"staffId": f"user{i}"} for i in range(12)]
    anchor = await _receive(adapter, "question", "alice", atUsers=users)
    payload = await _send(adapter, anchor)
    assert payload["at"]["atUserIds"] == ["alice"] + [f"user{i}" for i in range(9)]

    # Don't truncate an otherwise valid answer to make room for the mentions.
    answer = "x" * adapter.MAX_MESSAGE_LENGTH
    anchor = await _receive(adapter, "long", "alice")
    payload = await _send(adapter, anchor, answer)
    assert payload["markdown"]["text"] == answer
    assert "at" not in payload


@pytest.mark.plugin_registry
async def test_profile_yaml_and_explicit_dotenv_override(_isolated_hermes_home):
    from gateway.config import Platform, load_gateway_config
    from hermes_cli.env_loader import load_hermes_dotenv

    (_isolated_hermes_home / "config.yaml").write_text(
        "platforms:\n  dingtalk:\n    enabled: true\n    at_sender: true\n    at_mentioned: true\n",
        encoding="utf-8",
    )
    (_isolated_hermes_home / ".env").write_text("DINGTALK_AT_MENTIONED=false\n", encoding="utf-8")
    with patch.dict(os.environ):
        load_hermes_dotenv(hermes_home=_isolated_hermes_home, load_external_secrets=False)
        config = load_gateway_config().platforms[Platform("dingtalk")]
        adapter = _adapter(**config.extra)
        anchor = await _receive(adapter, "question", "alice", atUsers=[{"staffId": "bob"}])
        assert (await _send(adapter, anchor))["at"]["atUserIds"] == ["alice"]
