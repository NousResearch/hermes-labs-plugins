"""WeCom approval-delegation button cards (template_card).

The adapter builds a template_card with one button per offered approval choice; a click
arrives as a ``template_card_event`` message. When the prompt carries an admin binding
(approval delegation) only that admin in the expected chat may answer it — a forwarded
card or another chat member is ignored and the task stays answerable by the real admin.
"""

import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from gateway.config import PlatformConfig
from wecom_plugin.adapter import WeComAdapter
from wecom_plugin.media import APP_CMD_SEND


def _adapter(**extra):
    return WeComAdapter(PlatformConfig(enabled=True, extra=extra))


def _prompt(**overrides):
    prompt = SimpleNamespace(
        chat_id="chat-admin",
        session_key="agent:main:wecom:dm:chat-admin",
        actions=[("✅ Allow Once", "once", "primary"), ("✅ Session", "session", ""),
                 ("✅ Always", "always", ""), ("❌ Deny", "deny", "danger")],
        command="rm -rf /tmp/x", description="dangerous deletion", text="full prompt",
        request_id="req-1", admin_user_id="79b3f488", metadata=None, smart_denied=False,
    )
    for key, value in overrides.items():
        setattr(prompt, key, value)
    return prompt


def _click_body(task_id: str, *, event_key: str = "approve", sender: str = "79b3f488",
                chat_id: str = "chat-admin", chattype: str = "single") -> dict:
    return {
        "msgtype": "template_card_event",
        "chattype": chattype,
        "chatid": chat_id,
        "from": {"userid": sender},
        "template_card_event": {"event_key": event_key, "task_id": task_id},
    }


class TestApprovalCardSend:
    def test_adapter_declares_delegation_admin_gate(self):
        assert WeComAdapter._enforces_delegation_admin_identity is True

    @pytest.mark.asyncio
    async def test_prompt_sends_template_card_and_binds_admin(self, monkeypatch):
        adapter = _adapter()
        sent = {}

        async def fake_send_request(cmd, body, timeout=15.0):
            sent.update(cmd=cmd, body=body)
            return {"errcode": 0, "headers": {"req_id": "msg-1"}}

        monkeypatch.setattr(adapter, "_send_request", fake_send_request)
        result = await adapter._send_exec_approval_prompt(_prompt())

        assert result.success is True and result.message_id == "msg-1"
        assert sent["cmd"] == APP_CMD_SEND
        assert sent["body"]["chatid"] == "chat-admin"
        card = sent["body"]["template_card"]
        assert sent["body"]["msgtype"] == "template_card"
        assert card["card_type"] == "button_interaction"
        keys = [b["key"] for b in card["button_list"]]
        assert keys == ["approve", "approve_session", "approve_always", "deny"]
        assert [b["style"] for b in card["button_list"]] == [1, 1, 1, 2]
        task_id = card["task_id"]
        stored = adapter._approval_tasks[task_id]
        assert stored[0] == "agent:main:wecom:dm:chat-admin"
        assert stored[1] == "chat-admin"
        assert stored[2] == "79b3f488"
        assert stored[3] == "req-1"

    @pytest.mark.asyncio
    async def test_deny_only_prompt_offers_only_deny_button(self, monkeypatch):
        adapter = _adapter()
        sent = {}

        async def fake_send_request(cmd, body, timeout=15.0):
            sent.update(body=body)
            return {"errcode": 0, "headers": {"req_id": "msg-d"}}

        monkeypatch.setattr(adapter, "_send_request", fake_send_request)
        result = await adapter._send_exec_approval_prompt(_prompt(actions=[("❌ Deny", "deny", "danger")]))
        assert result.success is True
        assert [b["key"] for b in sent["body"]["template_card"]["button_list"]] == ["deny"]

    @pytest.mark.asyncio
    async def test_group_chat_uses_passive_reply(self, monkeypatch):
        adapter = _adapter()
        adapter._group_chat_ids.add("group-1")
        adapter._last_chat_req_ids["group-1"] = "req-inbound"
        reply = AsyncMock(return_value={"errcode": 0, "headers": {"req_id": "msg-2"}})

        async def unexpected_proactive(*_a, **_kw):
            raise AssertionError("group card must not use APP_CMD_SEND")

        monkeypatch.setattr(adapter, "_send_reply_request", reply)
        monkeypatch.setattr(adapter, "_send_request", unexpected_proactive)
        result = await adapter._send_exec_approval_prompt(_prompt(chat_id="group-1"))

        assert result.success is True
        assert reply.await_args.args[0] == "req-inbound"
        assert reply.await_args.args[1]["msgtype"] == "template_card"
        assert len(adapter._approval_tasks) == 1

    @pytest.mark.asyncio
    async def test_group_chat_without_req_id_fails_and_drops_task(self, monkeypatch):
        adapter = _adapter()
        adapter._group_chat_ids.add("group-1")
        result = await adapter._send_exec_approval_prompt(_prompt(chat_id="group-1"))
        assert result.success is False
        assert not adapter._approval_tasks

    @pytest.mark.asyncio
    async def test_send_error_drops_task(self, monkeypatch):
        adapter = _adapter()

        async def fake_send_request(cmd, body, timeout=15.0):
            return {"errcode": 93000, "errmsg": "bad card"}

        monkeypatch.setattr(adapter, "_send_request", fake_send_request)
        result = await adapter._send_exec_approval_prompt(_prompt())
        assert result.success is False
        assert not adapter._approval_tasks


class TestApprovalCardClicks:
    @pytest.mark.parametrize("event_key,expected_text", [
        ("approve", "/approve req-1"),
        ("approve_session", "/approve session req-1"),
        ("approve_always", "/approve always req-1"),
        ("deny", "/deny req-1"),
    ])
    @pytest.mark.asyncio
    async def test_admin_click_dispatches_typed_command(self, event_key, expected_text, monkeypatch):
        adapter = _adapter()
        adapter._approval_tasks["task-1"] = ("sess", "chat-admin", "79b3f488", "req-1", time.monotonic())
        handle = AsyncMock()
        monkeypatch.setattr(adapter, "handle_message", handle)

        await adapter._handle_template_card_event(_click_body("task-1", event_key=event_key), {})

        assert handle.await_count == 1
        event = handle.await_args.args[0]
        assert event.text == expected_text
        assert event.source.user_id == "79b3f488"
        assert event.source.chat_id == "chat-admin"
        assert "task-1" not in adapter._approval_tasks

    @pytest.mark.asyncio
    async def test_other_chat_member_is_refused_and_task_retained(self, monkeypatch):
        adapter = _adapter()
        adapter._approval_tasks["task-1"] = ("sess", "chat-admin", "79b3f488", "req-1", time.monotonic())
        handle = AsyncMock()
        monkeypatch.setattr(adapter, "handle_message", handle)

        await adapter._handle_template_card_event(_click_body("task-1", sender="attacker"), {})

        assert handle.await_count == 0
        assert "task-1" in adapter._approval_tasks

    @pytest.mark.asyncio
    async def test_forwarded_card_from_other_chat_is_refused(self, monkeypatch):
        adapter = _adapter()
        adapter._approval_tasks["task-1"] = ("sess", "chat-admin", "79b3f488", "req-1", time.monotonic())
        handle = AsyncMock()
        monkeypatch.setattr(adapter, "handle_message", handle)

        await adapter._handle_template_card_event(
            _click_body("task-1", chat_id="other-chat"), {})

        assert handle.await_count == 0
        assert "task-1" in adapter._approval_tasks

    @pytest.mark.asyncio
    async def test_missing_clicker_id_is_refused_when_admin_bound(self, monkeypatch):
        adapter = _adapter()
        adapter._approval_tasks["task-1"] = ("sess", "chat-admin", "79b3f488", "req-1", time.monotonic())
        handle = AsyncMock()
        monkeypatch.setattr(adapter, "handle_message", handle)

        await adapter._handle_template_card_event(_click_body("task-1", sender=""), {})

        assert handle.await_count == 0
        assert "task-1" in adapter._approval_tasks

    @pytest.mark.asyncio
    async def test_click_blocked_by_dm_policy_keeps_task(self, monkeypatch):
        adapter = _adapter(dm_policy="disabled")  # admin id matches, but DM intake is off
        adapter._approval_tasks["task-1"] = ("sess", "chat-admin", "79b3f488", "req-1", time.monotonic())
        handle = AsyncMock()
        monkeypatch.setattr(adapter, "handle_message", handle)

        await adapter._handle_template_card_event(_click_body("task-1"), {})

        assert handle.await_count == 0
        assert "task-1" in adapter._approval_tasks

    @pytest.mark.asyncio
    async def test_expired_task_cannot_be_clicked(self, monkeypatch):
        adapter = _adapter()
        adapter._approval_tasks["task-1"] = ("sess", "chat-admin", "79b3f488", "req-1",
                                             time.monotonic() - 601.0)
        handle = AsyncMock()
        monkeypatch.setattr(adapter, "handle_message", handle)

        await adapter._handle_template_card_event(_click_body("task-1"), {})

        assert handle.await_count == 0
        assert "task-1" not in adapter._approval_tasks

    @pytest.mark.asyncio
    async def test_delegated_card_without_request_id_uses_bare_command(self, monkeypatch):
        adapter = _adapter()
        adapter._approval_tasks["task-1"] = ("sess", "chat-admin", "79b3f488", "", time.monotonic())
        handle = AsyncMock()
        monkeypatch.setattr(adapter, "handle_message", handle)

        await adapter._handle_template_card_event(_click_body("task-1"), {})

        assert handle.await_args.args[0].text == "/approve"

    @pytest.mark.asyncio
    async def test_unknown_task_id_is_refused(self, monkeypatch):
        adapter = _adapter()
        handle = AsyncMock()
        monkeypatch.setattr(adapter, "handle_message", handle)

        await adapter._handle_template_card_event(_click_body("no-such-task"), {})

        assert handle.await_count == 0

    @pytest.mark.asyncio
    async def test_unknown_event_key_does_not_consume_task(self, monkeypatch):
        adapter = _adapter()
        adapter._approval_tasks["task-1"] = ("sess", "chat-admin", "79b3f488", "req-1", time.monotonic())
        handle = AsyncMock()
        monkeypatch.setattr(adapter, "handle_message", handle)

        await adapter._handle_template_card_event(_click_body("task-1", event_key="bogus"), {})

        assert handle.await_count == 0
        assert "task-1" in adapter._approval_tasks

    @pytest.mark.asyncio
    async def test_group_click_follows_group_policy(self, monkeypatch):
        adapter = _adapter(group_policy="allowlist", group_allow_from=["group-1"])
        adapter._approval_tasks["task-1"] = ("sess", "group-1", "79b3f488", "req-1", time.monotonic())
        handle = AsyncMock()
        monkeypatch.setattr(adapter, "handle_message", handle)

        await adapter._handle_template_card_event(
            _click_body("task-1", chat_id="group-1", chattype="group"), {})

        assert handle.await_count == 1
        assert handle.await_args.args[0].text == "/approve req-1"

    @pytest.mark.asyncio
    async def test_group_click_blocked_by_group_policy_keeps_task(self, monkeypatch):
        adapter = _adapter(group_policy="allowlist", group_allow_from=["other-group"])
        adapter._approval_tasks["task-1"] = ("sess", "group-1", "79b3f488", "req-1", time.monotonic())
        handle = AsyncMock()
        monkeypatch.setattr(adapter, "handle_message", handle)

        await adapter._handle_template_card_event(
            _click_body("task-1", chat_id="group-1", chattype="group"), {})

        assert handle.await_count == 0
        assert "task-1" in adapter._approval_tasks

    @pytest.mark.asyncio
    async def test_local_card_without_admin_binding_accepts_sender_in_expected_chat(self, monkeypatch):
        adapter = _adapter()
        adapter._approval_tasks["task-1"] = ("sess", "chat-admin", "", "req-1", time.monotonic())
        handle = AsyncMock()
        monkeypatch.setattr(adapter, "handle_message", handle)

        await adapter._handle_template_card_event(_click_body("task-1", sender="someone"), {})

        assert handle.await_count == 1
        assert handle.await_args.args[0].text == "/approve"  # local selector syntax differs: bare command
        assert "task-1" not in adapter._approval_tasks

    def test_stale_task_expires(self):
        adapter = _adapter()
        adapter._approval_tasks["old"] = ("sess", "chat", "admin", "", time.monotonic() - 601.0)
        adapter._approval_tasks["fresh"] = ("sess", "chat", "admin", "", time.monotonic())
        adapter._expire_approval_tasks()
        assert "old" not in adapter._approval_tasks
        assert "fresh" in adapter._approval_tasks


class TestTemplateCardEventRouting:
    @pytest.mark.asyncio
    async def test_on_message_intercepts_template_card_event(self, monkeypatch):
        adapter = _adapter()
        handler = AsyncMock()
        monkeypatch.setattr(adapter, "_handle_template_card_event", handler)
        payload = {"body": _click_body("task-1"), "headers": {"req_id": "req-x"}}

        await adapter._on_message(payload)

        handler.assert_awaited_once()
        assert handler.await_args.args[0] is payload["body"]
        assert handler.await_args.args[1] is payload
