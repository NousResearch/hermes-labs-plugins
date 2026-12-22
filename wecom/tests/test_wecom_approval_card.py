"""WeCom native exec-approval button cards (template_card + template_card_event)."""

import asyncio
import re
import time
from unittest.mock import AsyncMock

import pytest

from gateway.config import PlatformConfig
from gateway.platforms.base import ExecApprovalPrompt, SendResult
from wecom_plugin.adapter import APPROVAL_CARD_ACTION_URL


def _adapter(**extra):
    from wecom_plugin.adapter import WeComAdapter

    return WeComAdapter(PlatformConfig(enabled=True, extra=extra))


def _prompt(**overrides):
    data = {
        "chat_id": "user-1",
        "session_key": "wecom:user-1",
        "text": "approval text",
        "actions": [("Allow Once", "once", "primary"), ("Deny", "deny", "danger")],
        "command": "rm -rf /tmp/x",
        "description": "dangerous command",
        "smart_denied": False,
        "metadata": {"example": "meta"},
        "request_id": "req-1",
    }
    data.update(overrides)
    return ExecApprovalPrompt(**data)


def _payload(task_id, event_key="once", *, chat_id="user-1", chat_type="single",
             user_id="user-1", req_id="event-req-1"):
    return {
        "cmd": "aibot_event_callback",
        "headers": {"req_id": req_id},
        "body": {
            "chatid": chat_id,
            "chattype": chat_type,
            "from": {"userid": user_id},
            "msgtype": "event",
            "event": {"eventtype": "template_card_event", "event_key": event_key, "task_id": task_id},
        },
    }


def _state(task_id, **overrides):
    data = {
        "session_key": "wecom:user-1",
        "request_id": "req-1",
        "chat_id": "user-1",
        "choices": ("once", "deny"),
        "labels": {"once": "Allow Once", "deny": "Deny"},
        "created_at": time.monotonic(),
    }
    data.update(overrides)
    return data


class TestApprovalPromptCard:
    @pytest.mark.asyncio
    async def test_sends_text_and_template_card_and_tracks_state(self):
        adapter = _adapter(dm_policy="pairing")
        adapter.send = AsyncMock(return_value=SendResult(success=True, message_id="text-1"))
        adapter._send_template_card = AsyncMock(return_value=SendResult(success=True, message_id="card-1"))

        result = await adapter._send_exec_approval_prompt(_prompt())

        assert result.success is True
        args, kwargs = adapter.send.await_args
        assert args[1] == "approval text"
        assert kwargs["metadata"]["is_approval_prompt"] is True
        card_args, card_kwargs = adapter._send_template_card.await_args
        card = card_args[1]
        assert card["card_type"] == "button_interaction"
        assert [button["key"] for button in card["button_list"]] == ["once", "deny"]
        assert [button["text"] for button in card["button_list"]] == ["Allow Once", "Deny"]
        # WeCom button styles: 1 solid blue (primary), 3 red text (danger).
        assert [button["style"] for button in card["button_list"]] == [1, 3]
        assert card["task_id"].startswith("appr-")
        assert re.fullmatch(r"appr-[0-9a-f]{32}", card["task_id"])  # [0-9A-Za-z_-@], <=128 bytes
        # card_action is optional on button_interaction; a type-1 action without url fails the send (42028).
        assert "card_action" not in card
        assert card_kwargs["is_control"] is True
        state = adapter._approval_cards[card["task_id"]]
        assert state["session_key"] == "wecom:user-1"
        assert state["request_id"] == "req-1"
        assert state["chat_id"] == "user-1"
        assert state["choices"] == ("once", "deny")
        assert state["labels"] == {"once": "Allow Once", "deny": "Deny"}

    @pytest.mark.asyncio
    async def test_without_request_id_falls_back_to_text(self):
        adapter = _adapter(dm_policy="pairing")
        adapter.send = AsyncMock(return_value=SendResult(success=True))
        adapter._send_template_card = AsyncMock()

        result = await adapter._send_exec_approval_prompt(_prompt(request_id=None))

        assert result.success is False
        adapter.send.assert_not_awaited()
        adapter._send_template_card.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_card_send_failure_drops_pending_state(self):
        adapter = _adapter(dm_policy="pairing")
        adapter.send = AsyncMock(return_value=SendResult(success=True))
        adapter._send_template_card = AsyncMock(return_value=SendResult(success=False, error="boom"))

        result = await adapter._send_exec_approval_prompt(_prompt())

        assert result.success is False
        assert adapter._approval_cards == {}

    @pytest.mark.asyncio
    async def test_base_send_exec_approval_drives_card_override(self):
        adapter = _adapter(dm_policy="pairing")
        adapter.send = AsyncMock(return_value=SendResult(success=True, message_id="text-int"))
        adapter._send_template_card = AsyncMock(return_value=SendResult(success=True, message_id="card-int"))

        result = await adapter.send_exec_approval(
            chat_id="user-2", command="echo hi", session_key="wecom:user-2",
            description="integration test", metadata={}, allow_permanent=False,
            allow_session=True, smart_denied=False, request_id="req-int")

        assert result.success is True
        card = adapter._send_template_card.await_args.args[1]
        assert [button["key"] for button in card["button_list"]] == ["once", "session", "deny"]
        assert [button["text"] for button in card["button_list"]] == ["Allow Once", "Session", "Deny"]
        assert adapter._approval_cards[card["task_id"]]["request_id"] == "req-int"


class TestApprovalCardClicks:
    @pytest.mark.asyncio
    async def test_click_resolves_exact_request_and_updates_card(self, monkeypatch):
        adapter = _adapter(dm_policy="pairing")
        task_id = "appr-1"
        adapter._approval_cards[task_id] = _state(task_id)
        calls = {}

        def fake_refusal(session_key, user_id, **kwargs):
            calls["refusal"] = (session_key, user_id, kwargs)
            return None

        def fake_resolve(session_key, choice, request_id, **kwargs):
            calls["resolve"] = (session_key, choice, request_id, kwargs)
            return 1

        monkeypatch.setattr("gateway.approval_actor.approval_refusal", fake_refusal)
        monkeypatch.setattr("approval.gate.resolve_gateway_approval_card", fake_resolve)
        updates = []
        monkeypatch.setattr(adapter, "_schedule_approval_card_update", lambda *args: updates.append(args))

        await adapter._dispatch_payload(_payload(task_id))

        assert calls["refusal"][0:2] == ("wecom:user-1", "user-1")
        assert calls["resolve"][0:3] == ("wecom:user-1", "once", "req-1")
        assert calls["resolve"][3]["actor_id"] == "user-1"
        assert task_id not in adapter._approval_cards
        assert len(updates) == 1
        req_id, card, userids = updates[0]
        assert req_id == "event-req-1"
        assert card["card_type"] == "text_notice"
        # card_action is required on text_notice and its type must be 1 or 2 (url then mandatory).
        assert card["card_action"] == {"type": 1, "url": APPROVAL_CARD_ACTION_URL}
        assert card["main_title"]["title"] == "Allow Once"
        assert "approved" in card["sub_title_text"].lower()
        assert userids is None

    @pytest.mark.asyncio
    async def test_unauthorized_click_keeps_request_and_only_updates_that_user(self, monkeypatch):
        adapter = _adapter(dm_policy="pairing")
        task_id = "appr-unauth"
        adapter._approval_cards[task_id] = _state(task_id)
        monkeypatch.setattr("gateway.approval_actor.approval_refusal", lambda *args, **kwargs: "requester")
        resolve = AsyncMock(return_value=0)
        monkeypatch.setattr("approval.gate.resolve_gateway_approval_card", resolve)
        updates = []
        monkeypatch.setattr(adapter, "_schedule_approval_card_update", lambda *args: updates.append(args))

        await adapter._dispatch_payload(_payload(task_id, user_id="someone-else"))

        resolve.assert_not_awaited()
        assert task_id in adapter._approval_cards
        assert len(updates) == 1
        _, card, userids = updates[0]
        assert userids == ["someone-else"]
        assert card["main_title"]["title"] == "Action not allowed"

    @pytest.mark.asyncio
    async def test_click_from_another_chat_is_ignored(self, monkeypatch):
        adapter = _adapter(group_policy="open")
        task_id = "appr-chat"
        adapter._approval_cards[task_id] = _state(task_id, chat_id="group-1")
        resolve = AsyncMock(return_value=1)
        monkeypatch.setattr("approval.gate.resolve_gateway_approval_card", resolve)
        updates = []
        monkeypatch.setattr(adapter, "_schedule_approval_card_update", lambda *args: updates.append(args))

        await adapter._dispatch_payload(_payload(task_id, chat_id="group-2", chat_type="group"))

        resolve.assert_not_awaited()
        assert task_id in adapter._approval_cards
        assert updates == []

    @pytest.mark.asyncio
    async def test_expired_request_updates_card_to_expired(self, monkeypatch):
        adapter = _adapter(dm_policy="pairing")
        task_id = "appr-expired"
        adapter._approval_cards[task_id] = _state(task_id)
        monkeypatch.setattr("gateway.approval_actor.approval_refusal", lambda *args, **kwargs: None)
        monkeypatch.setattr("approval.gate.resolve_gateway_approval_card", lambda *args, **kwargs: 0)
        updates = []
        monkeypatch.setattr(adapter, "_schedule_approval_card_update", lambda *args: updates.append(args))

        await adapter._dispatch_payload(_payload(task_id))

        assert task_id not in adapter._approval_cards
        assert len(updates) == 1
        _, card, _ = updates[0]
        assert card["main_title"]["title"] == "Approval expired"

    @pytest.mark.asyncio
    async def test_disconnected_event_suppresses_reconnect(self):
        adapter = _adapter()
        adapter._running = True

        await adapter._dispatch_payload({
            "cmd": "aibot_event_callback",
            "headers": {"req_id": "event-req-6"},
            "body": {"event_type": "disconnected_event"},
        })

        assert adapter._running is False


class TestApprovalCardTransport:
    @pytest.mark.asyncio
    async def test_update_uses_event_req_id_and_update_template_card_body(self):
        adapter = _adapter()
        adapter._send_reply_request = AsyncMock(return_value={"errcode": 0})

        await adapter._update_template_card(
            "event-req-5", {"card_type": "text_notice", "task_id": "appr-x"}, ["user-1"])

        args, kwargs = adapter._send_reply_request.await_args
        assert args[0] == "event-req-5"
        assert args[1]["response_type"] == "update_template_card"
        assert args[1]["template_card"]["task_id"] == "appr-x"
        assert args[1]["userids"] == ["user-1"]
        assert kwargs["cmd"] == "aibot_respond_update_msg"

    @pytest.mark.asyncio
    async def test_group_card_uses_cached_inbound_req_id(self):
        adapter = _adapter(group_policy="open")
        adapter._group_chat_ids.add("group-3")
        adapter._last_chat_req_ids["group-3"] = "req-group-3"
        adapter._send_reply_request = AsyncMock(return_value={"errcode": 0})
        try:
            result = await adapter._send_template_card(
                "group-3", {"card_type": "text_notice", "task_id": "appr-group"})

            assert result.success is True
            args, _ = adapter._send_reply_request.await_args
            assert args[0] == "req-group-3"
            assert args[1]["msgtype"] == "template_card"
            assert args[1]["template_card"]["task_id"] == "appr-group"
        finally:
            for task in list(adapter._chat_workers.values()) + list(adapter._control_workers.values()):
                task.cancel()
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass
