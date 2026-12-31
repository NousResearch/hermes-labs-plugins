"""Tests for DingTalk platform adapter."""
import asyncio
import json
import sys
from dataclasses import replace
from importlib.util import module_from_spec
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from gateway.config import PlatformConfig

class _FakeDingTalkModel:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)

class _FakeChatbotMessage(SimpleNamespace):
    @classmethod
    def from_dict(cls, data):
        data = data or {}
        return cls(
            message_id=data.get("msgId") or data.get("messageId") or data.get("message_id") or "",
            conversation_id=data.get("conversationId") or data.get("conversation_id") or "",
            conversation_type=str(data.get("conversationType") or data.get("conversation_type") or "1"),
            sender_id=data.get("senderId") or data.get("sender_id") or "",
            sender_staff_id=data.get("senderStaffId") or data.get("sender_staff_id") or data.get("senderId") or "",
            sender_nick=data.get("senderNick") or data.get("sender_nick") or "",
            text=data.get("text") or "",
            rich_text=data.get("richText") or data.get("rich_text"),
            rich_text_content=data.get("richTextContent") or data.get("rich_text_content"),
            session_webhook=data.get("sessionWebhook") or data.get("session_webhook") or "",
            session_webhook_expired_time=data.get("sessionWebhookExpiredTime") or data.get("session_webhook_expired_time") or 0,
            create_at=data.get("createAt") or data.get("create_at") or 0,
            at_users=data.get("atUsers") or data.get("at_users") or [],
            is_in_at_list=bool(data.get("isInAtList") or data.get("is_in_at_list")),
        )

@pytest.fixture(autouse=True)
def _fake_dingtalk_optional_sdks(monkeypatch):
    """Keep DingTalk adapter tests hermetic when optional SDKs are absent."""
    import dingtalk_plugin.adapter as dt

    card_models = SimpleNamespace(**{
        name: _FakeDingTalkModel
        for name in (
            "CreateCardRequest",
            "CreateCardRequestCardData",
            "CreateCardRequestImGroupOpenSpaceModel",
            "CreateCardRequestImRobotOpenSpaceModel",
            "CreateCardHeaders",
            "DeliverCardRequest",
            "DeliverCardRequestImGroupOpenDeliverModel",
            "DeliverCardRequestImRobotOpenDeliverModel",
            "DeliverCardHeaders",
            "StreamingUpdateRequest",
            "StreamingUpdateHeaders",
        )
    })
    robot_models = SimpleNamespace(**{
        name: _FakeDingTalkModel
        for name in (
            "RobotReplyEmotionRequestTextEmotion",
            "RobotReplyEmotionRequest",
            "RobotReplyEmotionHeaders",
            "RobotRecallEmotionRequestTextEmotion",
            "RobotRecallEmotionRequest",
            "RobotRecallEmotionHeaders",
            "RobotMessageFileDownloadRequest",
            "RobotMessageFileDownloadHeaders",
        )
    })

    monkeypatch.setattr(dt, "ChatbotMessage", _FakeChatbotMessage, raising=False)
    monkeypatch.setattr(
        dt,
        "AckMessage",
        SimpleNamespace(STATUS_OK=200, STATUS_SYSTEM_EXCEPTION=500),
        raising=False,
    )
    monkeypatch.setattr(dt, "tea_util_models", SimpleNamespace(RuntimeOptions=_FakeDingTalkModel), raising=False)
    monkeypatch.setattr(dt, "dingtalk_card_models", card_models, raising=False)
    monkeypatch.setattr(dt, "dingtalk_robot_models", robot_models, raising=False)

# ---------------------------------------------------------------------------
# Requirements check
# ---------------------------------------------------------------------------

class TestDingTalkRequirements:

    def test_returns_false_when_env_vars_missing(self, monkeypatch):
        monkeypatch.setattr(
            "dingtalk_plugin.adapter.DINGTALK_STREAM_AVAILABLE", True
        )
        monkeypatch.setattr("dingtalk_plugin.adapter.HTTPX_AVAILABLE", True)
        monkeypatch.delenv("DINGTALK_CLIENT_ID", raising=False)
        monkeypatch.delenv("DINGTALK_CLIENT_SECRET", raising=False)
        from dingtalk_plugin.adapter import check_dingtalk_requirements
        assert check_dingtalk_requirements() is False

# ---------------------------------------------------------------------------
# Adapter construction
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Deduplication
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Send
# ---------------------------------------------------------------------------

class TestSend:

    @pytest.mark.asyncio
    async def test_send_posts_to_webhook(self):
        from dingtalk_plugin.adapter import DingTalkAdapter
        adapter = DingTalkAdapter(PlatformConfig(enabled=True))

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = "OK"

        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_response)
        adapter._http_client = mock_client

        result = await adapter.send(
            "chat-123", "Hello!",
            metadata={"session_webhook": "https://dingtalk.example/webhook"}
        )
        assert result.success is True
        mock_client.post.assert_called_once()
        call_args = mock_client.post.call_args
        assert call_args[0][0] == "https://dingtalk.example/webhook"
        payload = call_args[1]["json"]
        assert payload["msgtype"] == "markdown"
        assert payload["markdown"]["text"] == "Hello!"

    @pytest.mark.asyncio
    async def test_send_image_renders_markdown_image(self):
        from dingtalk_plugin.adapter import DingTalkAdapter
        adapter = DingTalkAdapter(PlatformConfig(enabled=True))

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = "OK"

        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_response)
        adapter._http_client = mock_client

        result = await adapter.send_image(
            "chat-123",
            "https://example.com/demo.png",
            caption="Screenshot",
            metadata={"session_webhook": "https://dingtalk.example/webhook"},
        )

        assert result.success is True
        payload = mock_client.post.call_args.kwargs["json"]
        assert payload["msgtype"] == "markdown"
        assert payload["markdown"]["text"] == "Screenshot\n\n![image](https://example.com/demo.png)"

# ---------------------------------------------------------------------------
# Connect / disconnect
# ---------------------------------------------------------------------------

class TestConnect:

    @pytest.mark.asyncio
    async def test_connect_fails_without_sdk(self, monkeypatch):
        monkeypatch.setattr(
            "dingtalk_plugin.adapter.DINGTALK_STREAM_AVAILABLE", False
        )
        from dingtalk_plugin.adapter import DingTalkAdapter
        adapter = DingTalkAdapter(PlatformConfig(enabled=True))
        result = await adapter.connect()
        assert result is False

    @pytest.mark.asyncio
    @pytest.mark.plugin_registry
    async def test_connect_dispatches_inbound_when_sdk_becomes_available(self, monkeypatch):
        from dingtalk_plugin import adapter as dt
        from gateway.platform_registry import PlatformRegistry, platform_registry

        sdk = pytest.importorskip("dingtalk_stream")
        # Load a fresh adapter while the SDK import fails, then let Python find it again.
        recovered = module_from_spec(dt.__spec__)
        with monkeypatch.context() as unavailable:
            unavailable.setitem(sys.modules, "dingtalk_stream", None)
            dt.__spec__.loader.exec_module(recovered)

        registry = PlatformRegistry()
        registry.register(replace(
            platform_registry.get("dingtalk"),
            adapter_factory=recovered.DingTalkAdapter,
            check_fn=recovered.dingtalk_deps_present,
            ensure_deps_fn=recovered.ensure_dingtalk_deps,
        ))
        adapter = registry.create_adapter("dingtalk", PlatformConfig(
            enabled=True, extra={"client_id": "client", "client_secret": "secret"},
        ))
        assert adapter is not None
        monkeypatch.setattr(adapter, "_run_stream", AsyncMock())
        delivered = asyncio.get_running_loop().create_future()

        async def on_message(message):
            delivered.set_result(message.text.content)

        monkeypatch.setattr(adapter, "_on_message", on_message)
        try:
            assert await adapter.connect()
            client = adapter._stream_client
            client.pre_start()
            client.websocket = SimpleNamespace(send=AsyncMock(), close=AsyncMock())
            await client.route_message({
                "type": "CALLBACK",
                "headers": {"topic": sdk.ChatbotMessage.TOPIC, "messageId": "offline-frame"},
                "data": json.dumps({"msgtype": "text", "text": {"content": "hello"}}),
            })
            ack = json.loads(client.websocket.send.await_args.args[0])
            assert ack["code"] == 200
            assert ack["headers"]["messageId"] == "offline-frame"
            assert await asyncio.wait_for(delivered, timeout=5) == "hello"
        finally:
            await adapter.disconnect()

    @pytest.mark.asyncio
    async def test_disconnect_finalizes_open_streaming_cards(self):
        """Streaming cards must be finalized before HTTP client closes."""
        from unittest.mock import AsyncMock
        from dingtalk_plugin.adapter import DingTalkAdapter
        adapter = DingTalkAdapter(PlatformConfig(enabled=True))
        adapter._http_client = AsyncMock()
        adapter._stream_task = None
        adapter._streaming_cards = {
            "chat-1": {"track-a": "last content"},
            "chat-2": {"track-b": "other"},
        }

        close_calls = []

        async def fake_close_siblings(chat_id):
            # HTTP client must still be alive at call time.
            assert adapter._http_client is not None, (
                "HTTP client was already closed before card finalization"
            )
            close_calls.append(chat_id)
            adapter._streaming_cards.pop(chat_id, None)

        with patch.object(adapter, "_close_streaming_siblings", side_effect=fake_close_siblings):
            await adapter.disconnect()

        assert set(close_calls) == {"chat-1", "chat-2"}
        assert adapter._streaming_cards == {}
        assert adapter._http_client is None

# ---------------------------------------------------------------------------
# Platform enum
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# SDK compatibility regression tests (dingtalk-stream >= 0.20 / 0.24)
# ---------------------------------------------------------------------------

class TestWebhookDomainAllowlist:
    """Guard the webhook origin allowlist against regression.

    The SDK started returning reply webhooks on ``oapi.dingtalk.com`` in
    addition to ``api.dingtalk.com``. Both must be accepted, and hostile
    lookalikes must still be rejected (SSRF defence-in-depth).
    """

    def test_api_domain_accepted(self):
        from dingtalk_plugin.adapter import _DINGTALK_WEBHOOK_RE
        assert _DINGTALK_WEBHOOK_RE.match(
            "https://api.dingtalk.com/robot/send?access_token=x"
        )

    def test_oapi_domain_accepted(self):
        from dingtalk_plugin.adapter import _DINGTALK_WEBHOOK_RE
        assert _DINGTALK_WEBHOOK_RE.match(
            "https://oapi.dingtalk.com/robot/send?access_token=x"
        )

class TestExtractText:
    """_extract_text must handle both legacy and current SDK payload shapes.

    Before SDK 0.20 ``message.text`` was a ``dict`` with a ``content`` key.
    From 0.20 onward it is a ``TextContent`` dataclass whose ``__str__``
    returns ``"TextContent(content=...)"`` — falling back to ``str(text)``
    leaks that repr into the agent's input.
    """

    def test_text_as_textcontent_object(self):
        """SDK >= 0.20 shape: object with ``.content`` attribute."""
        from dingtalk_plugin.adapter import DingTalkAdapter

        class FakeTextContent:
            content = "hello from new sdk"

            def __str__(self):  # mimic real SDK repr
                return f"TextContent(content={self.content})"

        msg = MagicMock()
        msg.text = FakeTextContent()
        msg.rich_text_content = None
        msg.rich_text = None
        result = DingTalkAdapter._extract_text(msg)
        assert result == "hello from new sdk"
        assert "TextContent(" not in result

    def test_rich_text_content_new_shape(self):
        """SDK >= 0.20 exposes rich text as ``message.rich_text_content.rich_text_list``."""
        from dingtalk_plugin.adapter import DingTalkAdapter

        class FakeRichText:
            rich_text_list = [{"text": "hello "}, {"text": "world"}]

        msg = MagicMock()
        msg.text = None
        msg.rich_text_content = FakeRichText()
        msg.rich_text = None
        result = DingTalkAdapter._extract_text(msg)
        assert "hello" in result and "world" in result

    def test_empty_message(self):
        from dingtalk_plugin.adapter import DingTalkAdapter
        msg = MagicMock()
        msg.text = None
        msg.rich_text_content = None
        msg.rich_text = None
        assert DingTalkAdapter._extract_text(msg) == ""

    # --- Card / interactiveCard message handling (文档分享卡片) ---

    def test_card_with_dict_content_and_url(self):
        """card msgtype with extensions.card.content as dict with url key."""
        from dingtalk_plugin.adapter import DingTalkAdapter
        msg = MagicMock()
        msg.text = None
        msg.rich_text = None
        msg.message_type = "card"
        msg.extensions = {
            "card": {
                "title": "Q3经营分析报告",
                "content": {"url": "https://dingtalk.com/doc/abc123"},
            }
        }
        assert DingTalkAdapter._extract_text(msg) == "[文档] Q3经营分析报告 https://dingtalk.com/doc/abc123"

    def test_card_with_dict_content_docurl(self):
        """card msgtype with extensions.card.content as dict with docUrl key."""
        from dingtalk_plugin.adapter import DingTalkAdapter
        msg = MagicMock()
        msg.text = None
        msg.rich_text = None
        msg.message_type = "card"
        msg.extensions = {
            "card": {
                "title": "周报模板",
                "content": {"docUrl": "https://docs.dingtalk.com/xyz"},
            }
        }
        assert DingTalkAdapter._extract_text(msg) == "[文档] 周报模板 https://docs.dingtalk.com/xyz"

    def test_interactive_card_with_title_and_url(self):
        """interactiveCard msgtype with both title and biz_custom_action_url."""
        from dingtalk_plugin.adapter import DingTalkAdapter
        msg = MagicMock()
        msg.text = None
        msg.rich_text = None
        msg.message_type = "interactiveCard"
        msg.extensions = {
            "content": {
                "title": "项目看板",
                "biz_custom_action_url": "https://dingtalk.com/doc/kanban",
            }
        }
        assert DingTalkAdapter._extract_text(msg) == "[文档卡片] 项目看板 https://dingtalk.com/doc/kanban"

class TestExtractMedia:
    """_extract_media must split native voice rich-text items (auto-STT)
    from generic audio file uploads (kept as attachments, no STT)."""

    def _msg_with_rich_text(self, items):
        msg = MagicMock()
        msg.text = None
        msg.image_content = None
        msg.rich_text_content = None
        msg.rich_text = items
        return msg

    def test_richtext_reset_does_not_clobber_voice(self):
        """A richText envelope containing a native voice item must stay
        VOICE — the ``msg_type_str == "richText"`` re-derivation used to
        reset it to TEXT, dropping the voice note from the STT path
        (#38211, #38219)."""
        from dingtalk_plugin.adapter import DingTalkAdapter
        from gateway.platforms.event import MessageType

        msg = self._msg_with_rich_text(
            [{"type": "voice", "downloadCode": "dl_voice_rt"}]
        )
        msg.message_type = "richText"
        msg_type, urls, mtypes = DingTalkAdapter._extract_media(
            DingTalkAdapter, msg
        )
        assert msg_type == MessageType.VOICE
        assert urls == ["dl_voice_rt"]
        assert mtypes == ["audio"]

    def test_image_no_filename_still_photo(self):
        """msgtype='image' without fileName → still PHOTO (MIME heuristic)."""
        from dingtalk_plugin.adapter import DingTalkAdapter
        from gateway.platforms.event import MessageType

        msg = MagicMock()
        msg.text = None
        msg.image_content = None
        msg.rich_text_content = None
        msg.rich_text = None
        msg.message_type = "image"
        msg.extensions = {"content": {"downloadCode": "dl_img_noext"}}
        msg_type, urls, mtypes = DingTalkAdapter._extract_media(
            DingTalkAdapter, msg
        )
        assert msg_type == MessageType.PHOTO
        assert urls == ["dl_img_noext"]
        # Without fileName, mime defaults to octet-stream but msg_type_str=="image" still wins
        assert mtypes == ["application/octet-stream"]

# ---------------------------------------------------------------------------
# Group gating — require_mention + allowed_users (parity with other platforms)
# ---------------------------------------------------------------------------

def _make_gating_adapter(monkeypatch, *, extra=None, env=None):
    """Build a DingTalkAdapter with only the gating fields populated.

    Clears every DINGTALK_* gating env var before applying the caller's
    overrides so individual tests stay isolated.
    """
    for key in (
        "DINGTALK_REQUIRE_MENTION",
        "DINGTALK_MENTION_PATTERNS",
        "DINGTALK_FREE_RESPONSE_CHATS",
        "DINGTALK_ALLOWED_USERS",
    ):
        monkeypatch.delenv(key, raising=False)
    for key, value in (env or {}).items():
        monkeypatch.setenv(key, value)
    from dingtalk_plugin.adapter import DingTalkAdapter
    return DingTalkAdapter(PlatformConfig(enabled=True, extra=extra or {}))

class TestAllowedUsersGate:

    def test_empty_allowlist_allows_everyone(self, monkeypatch):
        adapter = _make_gating_adapter(monkeypatch)
        assert adapter._is_user_allowed("anyone", "any-staff") is True

    def test_matches_sender_id_case_insensitive(self, monkeypatch):
        adapter = _make_gating_adapter(
            monkeypatch, extra={"allowed_users": ["SenderABC"]}
        )
        assert adapter._is_user_allowed("senderabc", "") is True

class TestMentionPatterns:

    def test_pattern_matches_text(self, monkeypatch):
        adapter = _make_gating_adapter(
            monkeypatch, extra={"mention_patterns": ["^hermes"]}
        )
        assert adapter._message_matches_mention_patterns("hermes please help") is True
        assert adapter._message_matches_mention_patterns("please hermes help") is False

    def test_env_var_json_populates_patterns(self, monkeypatch):
        adapter = _make_gating_adapter(
            monkeypatch,
            env={"DINGTALK_MENTION_PATTERNS": '["^bot", "^assistant"]'},
        )
        assert len(adapter._mention_patterns) == 2
        assert adapter._message_matches_mention_patterns("bot ping") is True

class TestShouldProcessMessage:

    def test_dm_always_accepted(self, monkeypatch):
        adapter = _make_gating_adapter(
            monkeypatch, extra={"require_mention": True}
        )
        msg = MagicMock(is_in_at_list=False)
        assert adapter._should_process_message(msg, "hi", is_group=False, chat_id="dm1") is True

    def test_group_accepted_when_chat_in_free_response_list(self, monkeypatch):
        adapter = _make_gating_adapter(
            monkeypatch,
            extra={"require_mention": True, "free_response_chats": ["grp1"]},
        )
        msg = MagicMock(is_in_at_list=False)
        assert adapter._should_process_message(msg, "hi", is_group=True, chat_id="grp1") is True
        # Different group still blocked
        assert adapter._should_process_message(msg, "hi", is_group=True, chat_id="grp2") is False

# ---------------------------------------------------------------------------
# _IncomingHandler.process — session_webhook extraction & fire-and-forget
# ---------------------------------------------------------------------------

class TestIncomingHandlerProcess:
    """Verify that _IncomingHandler.process correctly converts callback data
    and dispatches message processing as a background task (fire-and-forget)
    so the SDK ACK is returned immediately."""

    @pytest.mark.asyncio
    async def test_process_returns_ack_immediately(self):
        """process() must not block on _on_message — it should return
        the ACK tuple before the message is fully processed."""
        from dingtalk_plugin.adapter import _IncomingHandler, DingTalkAdapter

        processing_started = asyncio.Event()
        processing_gate = asyncio.Event()

        async def slow_on_message(msg):
            processing_started.set()
            await processing_gate.wait()  # Block until we release

        adapter = DingTalkAdapter(PlatformConfig(enabled=True))
        adapter._on_message = slow_on_message
        handler = _IncomingHandler(adapter, asyncio.get_running_loop())

        callback = MagicMock()
        callback.data = {
            "msgtype": "text",
            "text": {"content": "test"},
            "senderId": "u",
            "conversationId": "c",
            "sessionWebhook": "https://oapi.dingtalk.com/x",
            "msgId": "m",
        }

        # process() should return immediately even though _on_message blocks
        result = await handler.process(callback)
        assert result[0] == 200

        # Clean up: release the gate so the background task finishes
        processing_gate.set()
        await asyncio.sleep(0.05)

# ---------------------------------------------------------------------------
# Text extraction — mention preservation + platform sanity
# ---------------------------------------------------------------------------

class TestExtractTextMentions:

    def test_preserves_at_mentions_in_text(self):
        """@mentions are routing signals (via isInAtList), not text to strip.

        Stripping all @handles collateral-damages emails, SSH URLs, and
        literal references the user wrote.
        """
        from dingtalk_plugin.adapter import DingTalkAdapter
        cases = [
            ("@bot hello", "@bot hello"),
            ("contact alice@example.com", "contact alice@example.com"),
            ("git@github.com:foo/bar.git", "git@github.com:foo/bar.git"),
            ("what does @openai think", "what does @openai think"),
            ("@机器人 转发给 @老王", "@机器人 转发给 @老王"),
        ]
        for text, expected in cases:
            msg = MagicMock()
            msg.text = text
            msg.rich_text = None
            msg.rich_text_content = None
            assert DingTalkAdapter._extract_text(msg) == expected, (
                f"mangled: {text!r} -> {DingTalkAdapter._extract_text(msg)!r}"
            )

# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Concurrency — chat-scoped message context
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Card lifecycle: finalize via metadata["streaming"]
# ---------------------------------------------------------------------------

class TestCardLifecycle:

    @pytest.fixture
    def adapter_with_card(self):
        from dingtalk_plugin.adapter import DingTalkAdapter
        a = DingTalkAdapter(PlatformConfig(
            enabled=True,
            extra={"card_template_id": "tmpl-1"},
        ))
        a._card_sdk = MagicMock()
        a._card_sdk.create_card_with_options_async = AsyncMock()
        a._card_sdk.deliver_card_with_options_async = AsyncMock()
        a._card_sdk.streaming_update_with_options_async = AsyncMock()
        a._http_client = AsyncMock()
        a._get_access_token = AsyncMock(return_value="token")
        # Minimal message context
        msg = MagicMock(
            conversation_id="chat-1",
            conversation_type="1",
            sender_staff_id="staff-1",
            message_id="user-msg-1",
        )
        a._message_contexts["chat-1"] = msg
        a._session_webhooks["chat-1"] = (
            "https://api.dingtalk.com/x", 9999999999999,
        )
        return a

    @pytest.mark.asyncio
    async def test_final_reply_finalizes_card(self, adapter_with_card):
        """send(reply_to=...) creates a closed card (final response path)."""
        a = adapter_with_card
        result = await a.send("chat-1", "Hello", reply_to="user-msg-1")
        assert result.success
        call = a._card_sdk.streaming_update_with_options_async.call_args
        assert call[0][0].is_finalize is True
        # Not tracked as streaming — it's already closed.
        assert "chat-1" not in a._streaming_cards

    @pytest.mark.asyncio
    async def test_intermediate_send_stays_streaming(self, adapter_with_card):
        """send() without reply_to creates an OPEN card (tool progress /
        commentary / streaming first chunk).  No flicker closed→streaming
        when edit_message follows."""
        a = adapter_with_card
        result = await a.send("chat-1", "💻 terminal: ls")
        assert result.success
        call = a._card_sdk.streaming_update_with_options_async.call_args
        assert call[0][0].is_finalize is False
        # Tracked for sibling cleanup.
        assert result.message_id in a._streaming_cards.get("chat-1", {})

    @pytest.mark.asyncio
    async def test_edit_message_finalize_fires_done(self, adapter_with_card):
        """Stream consumer's final edit_message(finalize=True) fires Done."""
        a = adapter_with_card
        fired: list[str] = []
        a._fire_done_reaction = lambda cid: fired.append(cid)

        await a.send("chat-1", "initial")
        # Reopen via edit_message(finalize=False) then close.
        await a.edit_message(
            chat_id="chat-1", message_id="track-X",
            content="streaming...", finalize=False,
        )
        await a.edit_message(
            chat_id="chat-1", message_id="track-X",
            content="final", finalize=True,
        )
        assert "chat-1" in fired

    @pytest.mark.asyncio
    @pytest.mark.parametrize("missing", ["template", "sdk"])
    async def test_edit_message_rejects_when_ai_cards_are_unavailable(self, missing):
        """Edits must not access the card SDK on webhook-only installations."""
        from dingtalk_plugin.adapter import DingTalkAdapter

        extra = {} if missing == "template" else {"card_template_id": "tmpl-1"}
        adapter = DingTalkAdapter(PlatformConfig(enabled=True, extra=extra))
        card_sdk = None if missing == "sdk" else MagicMock()
        adapter._card_sdk = card_sdk
        adapter._get_access_token = AsyncMock(return_value="token")

        result = await adapter.edit_message("chat-1", "track-1", "heartbeat")

        assert not result.success
        adapter._get_access_token.assert_not_awaited()
        if card_sdk is not None:
            assert card_sdk.mock_calls == []

    @pytest.mark.asyncio
    async def test_edit_message_streams_when_ai_cards_are_configured(self, adapter_with_card):
        """Configured cards retain the streaming edit path."""
        result = await adapter_with_card.edit_message("chat-1", "track-1", "heartbeat")

        assert result.success
        assert result.message_id == "track-1"
        adapter_with_card._card_sdk.streaming_update_with_options_async.assert_awaited_once()

# ---------------------------------------------------------------------------
# Inbound media local caching
# ---------------------------------------------------------------------------

_PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


class _FakeStreamResponse:
    def __init__(self, body: bytes, content_type: str = "application/octet-stream", exc: Exception | None = None):
        self._body = body
        self.headers = {"content-type": content_type}
        self._exc = exc

    def raise_for_status(self):
        if self._exc:
            raise self._exc

    async def aiter_bytes(self):
        yield self._body


class _FakeAsyncClient:
    def __init__(self, response: _FakeStreamResponse):
        self._response = response

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    def stream(self, method: str, url: str):
        resp = self._response

        class _CM:
            async def __aenter__(self):
                return resp

            async def __aexit__(self, *args):
                return None

        return _CM()


class TestCacheInboundMedia:
    """Resolved DingTalk media URLs must be cached locally so core native admission retains them."""

    @pytest.mark.asyncio
    async def test_caches_remote_png_with_octet_stream_header(self, monkeypatch):
        import os
        import utils.url_safety as url_safety
        from dingtalk_plugin.adapter import DingTalkAdapter
        from gateway.session_envelope import _drop_remote_media

        monkeypatch.setattr(url_safety, "is_safe_url", lambda _u: True)
        monkeypatch.setattr(
            url_safety,
            "create_ssrf_safe_async_client",
            lambda **_kw: _FakeAsyncClient(_FakeStreamResponse(_PNG_1X1, "application/octet-stream")),
        )

        adapter = DingTalkAdapter(PlatformConfig(enabled=True))
        msg = SimpleNamespace(extensions={})
        urls, mtypes = await adapter._cache_media_locally(
            ["https://static-legacy.dingtalk.com/media/pic_1"], ["image"], msg
        )

        assert len(urls) == 1
        assert os.path.isabs(urls[0]) and os.path.exists(urls[0])
        assert urls[0].endswith(".png")
        assert mtypes == ["image/png"]

        # Core native admission retains local paths instead of dropping them with a placeholder note.
        from gateway.platforms.event import MessageEvent, MessageType
        ev = MessageEvent(
            text="",
            message_type=MessageType.PHOTO,
            source=adapter.build_source(chat_id="cid-1", user_id="u-1", chat_type="dm"),
            message_id="m-1",
            media_urls=urls,
            media_types=mtypes,
        )
        admitted = _drop_remote_media(ev)
        assert admitted.text == ""
        assert admitted.media_urls == urls

    @pytest.mark.asyncio
    async def test_caches_remote_document_preserving_filename(self, monkeypatch):
        import os
        import utils.url_safety as url_safety
        from dingtalk_plugin.adapter import DingTalkAdapter

        monkeypatch.setattr(url_safety, "is_safe_url", lambda _u: True)
        monkeypatch.setattr(
            url_safety,
            "create_ssrf_safe_async_client",
            lambda **_kw: _FakeAsyncClient(_FakeStreamResponse(b"%PDF-1.4 demo", "application/pdf")),
        )

        adapter = DingTalkAdapter(PlatformConfig(enabled=True))
        msg = SimpleNamespace(extensions={"content": {"fileName": "report.pdf"}})
        urls, mtypes = await adapter._cache_media_locally(
            ["https://static-legacy.dingtalk.com/media/doc_1"], ["application/pdf"], msg
        )

        assert len(urls) == 1
        assert os.path.isabs(urls[0]) and os.path.exists(urls[0])
        assert urls[0].endswith("report.pdf")
        assert mtypes == ["application/pdf"]

    @pytest.mark.asyncio
    async def test_blocks_unsafe_url_and_degrades_gracefully(self, monkeypatch):
        import utils.url_safety as url_safety
        from dingtalk_plugin.adapter import DingTalkAdapter

        called = False

        def _should_not_dial(**_kw):
            nonlocal called
            called = True
            raise AssertionError("must not dial blocked URL")

        monkeypatch.setattr(url_safety, "is_safe_url", lambda _u: False)
        monkeypatch.setattr(url_safety, "create_ssrf_safe_async_client", _should_not_dial)

        adapter = DingTalkAdapter(PlatformConfig(enabled=True))
        msg = SimpleNamespace(extensions={})
        urls, mtypes = await adapter._cache_media_locally(
            ["http://169.254.169.254/latest/meta-data/"], ["image"], msg
        )

        assert not called
        assert urls == ["http://169.254.169.254/latest/meta-data/"]
        assert mtypes == ["image"]

    @pytest.mark.asyncio
    async def test_http_failure_falls_back_without_crashing(self, monkeypatch):
        import utils.url_safety as url_safety
        from dingtalk_plugin.adapter import DingTalkAdapter

        monkeypatch.setattr(url_safety, "is_safe_url", lambda _u: True)
        monkeypatch.setattr(
            url_safety,
            "create_ssrf_safe_async_client",
            lambda **_kw: _FakeAsyncClient(_FakeStreamResponse(b"", exc=RuntimeError("boom"))),
        )

        adapter = DingTalkAdapter(PlatformConfig(enabled=True))
        msg = SimpleNamespace(extensions={})
        urls, mtypes = await adapter._cache_media_locally(
            ["https://static-legacy.dingtalk.com/media/fail"], ["image"], msg
        )

        assert urls == ["https://static-legacy.dingtalk.com/media/fail"]
        assert mtypes == ["image"]

    @pytest.mark.asyncio
    async def test_skips_local_paths_and_unresolved_codes(self, tmp_path, monkeypatch):
        import utils.url_safety as url_safety
        from dingtalk_plugin.adapter import DingTalkAdapter

        monkeypatch.setattr(url_safety, "create_ssrf_safe_async_client", MagicMock(side_effect=AssertionError("should not download")))
        local_file = str(tmp_path / "already_local.png")
        adapter = DingTalkAdapter(PlatformConfig(enabled=True))
        msg = SimpleNamespace(extensions={})
        urls, mtypes = await adapter._cache_media_locally(
            [local_file, "raw_download_code_not_a_url"], ["image/png", "image"], msg
        )

        assert urls == [local_file, "raw_download_code_not_a_url"]
        assert mtypes == ["image/png", "image"]

    @pytest.mark.asyncio
    async def test_on_message_emits_local_cached_path_for_picture(self, monkeypatch):
        import os
        import utils.url_safety as url_safety
        from dingtalk_plugin.adapter import DingTalkAdapter

        monkeypatch.setattr(url_safety, "is_safe_url", lambda _u: True)
        monkeypatch.setattr(
            url_safety,
            "create_ssrf_safe_async_client",
            lambda **_kw: _FakeAsyncClient(_FakeStreamResponse(_PNG_1X1, "application/octet-stream")),
        )

        adapter = DingTalkAdapter(PlatformConfig(enabled=True))
        adapter._get_access_token = AsyncMock(return_value="tok")
        adapter._robot_sdk = MagicMock()
        adapter._sdk_call = AsyncMock(
            return_value=SimpleNamespace(body=SimpleNamespace(download_url="https://static-legacy.dingtalk.com/media/p1"))
        )
        captured = []
        adapter.handle_message = AsyncMock(side_effect=lambda ev: captured.append(ev))

        msg = _FakeChatbotMessage.from_dict({
            "msgId": "msg-pic-1",
            "conversationId": "cid-pic-1",
            "conversationType": "1",
            "senderId": "u-1",
            "senderStaffId": "staff-1",
            "senderNick": "Alice",
        })
        msg.message_type = "picture"
        msg.image_content = SimpleNamespace(download_code="dl_code_1")
        msg.extensions = {}

        await adapter._on_message(msg)

        assert len(captured) == 1
        ev = captured[0]
        assert len(ev.media_urls) == 1
        assert os.path.isabs(ev.media_urls[0]) and os.path.exists(ev.media_urls[0])
        assert ev.media_types == ["image/png"]


# ---------------------------------------------------------------------------
# Markdown preview titles + processing reactions (issue #155)
# ---------------------------------------------------------------------------

def _emotion_recorder(adapter):
    calls = []

    async def _record(open_msg_id, open_conversation_id, emoji_name, *, recall=False):
        calls.append((open_msg_id, open_conversation_id, emoji_name, recall))

    adapter._send_emotion = _record
    return calls


def _processing_event(chat_id="chat-1", msg_id="msg-1"):
    raw = _FakeChatbotMessage.from_dict({
        "msgId": msg_id,
        "conversationId": chat_id,
        "conversationType": "1",
        "senderId": "u-1",
        "senderStaffId": "staff-1",
        "senderNick": "Alice",
    })
    return SimpleNamespace(
        source=SimpleNamespace(chat_id=chat_id),
        message_id=msg_id,
        raw_message=raw,
    )


class TestMarkdownPreviewTitle:
    def _adapter(self, extra=None):
        from dingtalk_plugin.adapter import DingTalkAdapter
        adapter = DingTalkAdapter(PlatformConfig(enabled=True, extra=extra or {}))
        mock_response = MagicMock(status_code=200, text="OK")
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_response)
        adapter._http_client = mock_client
        return adapter, mock_client

    @pytest.mark.asyncio
    async def test_preview_title_uses_first_meaningful_line_stripped(self):
        adapter, mock_client = self._adapter({"markdown_title_preview": True})
        result = await adapter.send(
            "chat-123",
            "**订单已完成**，请查收 [详情](https://example.com/x) https://example.com/y\n\n第二行",
            metadata={"session_webhook": "https://dingtalk.example/webhook"},
        )
        assert result.success is True
        payload = mock_client.post.call_args.kwargs["json"]
        assert payload["markdown"]["title"] == "订单已完成，请查收 详情"
        assert payload["markdown"]["text"].startswith("**订单已完成**")

    @pytest.mark.asyncio
    async def test_default_title_stays_hermes_without_opt_in(self):
        adapter, mock_client = self._adapter()
        await adapter.send(
            "chat-123", "**订单已完成**",
            metadata={"session_webhook": "https://dingtalk.example/webhook"},
        )
        payload = mock_client.post.call_args.kwargs["json"]
        assert payload["markdown"]["title"] == "Hermes"

    @pytest.mark.asyncio
    async def test_image_only_reply_falls_back_to_hermes_title(self):
        adapter, mock_client = self._adapter({"markdown_title_preview": True})
        await adapter.send(
            "chat-123", "![截图](https://example.com/a.png)",
            metadata={"session_webhook": "https://dingtalk.example/webhook"},
        )
        payload = mock_client.post.call_args.kwargs["json"]
        assert payload["markdown"]["title"] == "Hermes"

    @pytest.mark.asyncio
    async def test_preview_skips_images_and_quote_markers(self):
        adapter, mock_client = self._adapter({"markdown_title_preview": True})
        await adapter.send(
            "chat-123", "![截图](https://example.com/a.png)\n\n> **已完成**\n正文",
            metadata={"session_webhook": "https://dingtalk.example/webhook"},
        )
        payload = mock_client.post.call_args.kwargs["json"]
        assert payload["markdown"]["title"] == "已完成"


class TestProcessingReactions:
    @pytest.mark.asyncio
    async def test_handler_process_adds_no_reaction_before_acceptance(self):
        from dingtalk_plugin.adapter import DingTalkAdapter, _IncomingHandler
        adapter = DingTalkAdapter(PlatformConfig(enabled=True))
        calls = _emotion_recorder(adapter)
        adapter._on_message = AsyncMock()
        handler = _IncomingHandler(adapter, asyncio.get_running_loop())
        callback = MagicMock()
        callback.data = {
            "msgtype": "text",
            "text": {"content": "test"},
            "senderId": "u",
            "conversationId": "c",
            "conversationType": "2",
            "sessionWebhook": "https://oapi.dingtalk.com/x",
            "msgId": "m-group-no-mention",
        }
        result = await handler.process(callback)
        assert result[0] == 200
        await asyncio.sleep(0.05)
        assert calls == []

    @pytest.mark.asyncio
    async def test_dropped_group_message_gets_no_reaction(self):
        from dingtalk_plugin.adapter import DingTalkAdapter
        adapter = DingTalkAdapter(PlatformConfig(
            enabled=True, extra={"require_mention": True},
        ))
        calls = _emotion_recorder(adapter)
        adapter.handle_message = AsyncMock()
        msg = _FakeChatbotMessage.from_dict({
            "msgId": "msg-group-1",
            "conversationId": "cid-group-1",
            "conversationType": "2",
            "senderId": "u-1",
            "senderStaffId": "staff-1",
            "senderNick": "Alice",
            "text": {"content": "hello without mention"},
        })
        await adapter._on_message(msg)
        await asyncio.sleep(0)
        assert calls == []
        adapter.handle_message.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_custom_status_text_is_temporary_and_cleared_without_done(self):
        from dingtalk_plugin._i18n import t
        from dingtalk_plugin.adapter import DingTalkAdapter
        from gateway.platforms.event import ProcessingOutcome
        adapter = DingTalkAdapter(PlatformConfig(
            enabled=True, typing_status_text="🤔 处理中",
        ))
        calls = _emotion_recorder(adapter)
        event = _processing_event()
        await adapter.on_processing_start(event)
        await adapter.on_processing_complete(event, ProcessingOutcome.SUCCESS)
        assert calls == [
            ("msg-1", "chat-1", "🤔 处理中", False),
            ("msg-1", "chat-1", "🤔 处理中", True),
        ]
        assert all(emoji != t("platform.dingtalk.emotion.done") for _, _, emoji, _ in calls)

    @pytest.mark.asyncio
    async def test_legacy_failure_clears_thinking_without_done(self):
        from dingtalk_plugin._i18n import t
        from dingtalk_plugin.adapter import DingTalkAdapter
        from gateway.platforms.event import ProcessingOutcome
        adapter = DingTalkAdapter(PlatformConfig(enabled=True))
        calls = _emotion_recorder(adapter)
        event = _processing_event()
        thinking = t("platform.dingtalk.emotion.thinking")
        await adapter.on_processing_start(event)
        await adapter.on_processing_complete(event, ProcessingOutcome.FAILURE)
        assert calls == [
            ("msg-1", "chat-1", thinking, False),
            ("msg-1", "chat-1", thinking, True),
        ]

    @pytest.mark.asyncio
    async def test_typing_indicator_false_sends_no_reactions(self):
        from dingtalk_plugin.adapter import DingTalkAdapter
        adapter = DingTalkAdapter(PlatformConfig(enabled=True, typing_indicator=False))
        calls = _emotion_recorder(adapter)
        event = _processing_event()
        adapter._message_contexts["chat-1"] = event.raw_message
        await adapter.on_processing_start(event)
        await adapter.send_typing("chat-1")
        adapter._fire_done_reaction("chat-1")
        await asyncio.sleep(0.05)
        assert calls == []

    @pytest.mark.asyncio
    async def test_send_typing_is_idempotent_and_stop_typing_clears(self):
        from dingtalk_plugin.adapter import DingTalkAdapter
        adapter = DingTalkAdapter(PlatformConfig(
            enabled=True, typing_status_text="🤔 处理中",
        ))
        calls = _emotion_recorder(adapter)
        event = _processing_event()
        adapter._message_contexts["chat-1"] = event.raw_message
        await adapter.send_typing("chat-1")
        await adapter.send_typing("chat-1")
        await adapter.stop_typing("chat-1")
        assert calls == [
            ("msg-1", "chat-1", "🤔 处理中", False),
            ("msg-1", "chat-1", "🤔 处理中", True),
        ]

    @pytest.mark.asyncio
    async def test_final_send_in_temporary_mode_never_adds_done(self):
        from dingtalk_plugin._i18n import t
        from dingtalk_plugin.adapter import DingTalkAdapter
        adapter = DingTalkAdapter(PlatformConfig(
            enabled=True, typing_status_text="🤔 处理中",
        ))
        calls = _emotion_recorder(adapter)
        event = _processing_event()
        adapter._message_contexts["chat-1"] = event.raw_message
        mock_response = MagicMock(status_code=200, text="OK")
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_response)
        adapter._http_client = mock_client
        await adapter.on_processing_start(event)
        result = await adapter.send(
            "chat-1", "**订单已完成**", reply_to="msg-1",
            metadata={"session_webhook": "https://dingtalk.example/webhook"},
        )
        assert result.success is True
        await asyncio.sleep(0.05)
        assert all(emoji != t("platform.dingtalk.emotion.done") for _, _, emoji, _ in calls)


# ---------------------------------------------------------------------------
# AI Card Tests
# ---------------------------------------------------------------------------
