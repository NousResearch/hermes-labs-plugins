"""DingTalk proactive delivery and local media tests.

All HTTP traffic is faked; no DingTalk account or network is required.
"""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from gateway.config import PlatformConfig
from gateway.platforms.base import SendResult

CHAT = "cid-test/abc="
STAFF = "275036181138007396"


class _FakeResponse:
    def __init__(self, status_code=200, payload=None, text=None):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.text = text if text is not None else json.dumps(self._payload)
        self.content = self.text.encode("utf-8")

    def json(self):
        return self._payload


class _RecordingClient:
    def __init__(self, response=None):
        self.response = response or _FakeResponse()
        self.calls = []

    async def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response


def _make_adapter(extra=None, response=None):
    from dingtalk_plugin.adapter import DingTalkAdapter

    adapter = DingTalkAdapter(PlatformConfig(enabled=True, extra=extra or {}))
    adapter._http_client = _RecordingClient(response)
    adapter._get_access_token = AsyncMock(return_value="tok")
    return adapter


def _request_body(call):
    return call[1]["json"]


# --------------------------------------------------------------------------- send() fallback


class TestSendFallsBackToProactivePush:

    @pytest.mark.asyncio
    async def test_no_webhook_uses_proactive_push(self):
        adapter = _make_adapter()
        adapter._proactive_push = AsyncMock(return_value=SendResult(success=True, message_id="p1"))

        result = await adapter.send(CHAT, "hello")

        assert result.success is True
        assert result.message_id == "p1"
        adapter._proactive_push.assert_awaited_once()
        assert adapter._http_client.calls == []

    @pytest.mark.asyncio
    async def test_proactive_failure_is_propagated(self):
        adapter = _make_adapter()
        adapter._proactive_push = AsyncMock(
            return_value=SendResult(success=False, error="DingTalk chat type is unknown"))

        result = await adapter.send(CHAT, "hello")

        assert result.success is False
        assert "chat type is unknown" in (result.error or "")

    @pytest.mark.asyncio
    async def test_no_proactive_result_reports_the_old_webhook_error(self):
        adapter = _make_adapter()
        adapter._proactive_push = AsyncMock(return_value=None)

        result = await adapter.send(CHAT, "hello")

        assert result.success is False
        assert "session_webhook" in (result.error or "")

    @pytest.mark.asyncio
    async def test_webhook_path_unchanged(self):
        adapter = _make_adapter()
        adapter._proactive_push = AsyncMock(return_value=SendResult(success=True))

        result = await adapter.send(
            CHAT, "hello", metadata={"session_webhook": "https://dingtalk.example/hook"})

        assert result.success is True
        adapter._proactive_push.assert_not_awaited()
        assert adapter._http_client.calls[0][0] == "https://dingtalk.example/hook"


# --------------------------------------------------------------------------- identity cache


class TestStaffIdAndChatTypeCache:

    def test_staff_id_and_chat_type_persist_across_restart(self):
        adapter = _make_adapter()
        adapter._remember_staff_id(CHAT, STAFF, is_group=True)

        assert json.loads(adapter._staff_ids_path().read_text(encoding="utf-8")) == {CHAT: STAFF}
        assert json.loads(adapter._chat_types_path().read_text(encoding="utf-8")) == {CHAT: "group"}

        restarted = _make_adapter()
        assert restarted._staff_id_for(CHAT) == STAFF
        assert restarted._chat_type_for(CHAT) == "group"

    def test_context_wins_over_config_and_metadata_can_override(self):
        adapter = _make_adapter(extra={"staff_id": "from-config"})
        adapter._message_contexts[CHAT] = SimpleNamespace(sender_staff_id=STAFF, conversation_type="2")

        assert adapter._staff_id_for(CHAT) == STAFF
        assert adapter._chat_type_for(CHAT) == "group"
        assert adapter._chat_type_for(CHAT, {"chat_type": "dm"}) == "dm"

    def test_explicit_config_staff_id_is_a_cold_start_dm_fallback(self):
        adapter = _make_adapter(extra={"staff_id": "from-config"})

        assert adapter._resolve_robot_target(CHAT) == ("dm", "from-config", None)

    def test_learned_staff_id_is_not_used_for_an_unknown_chat_type(self):
        adapter = _make_adapter()
        adapter._staff_ids[CHAT] = STAFF

        kind, destination, error = adapter._resolve_robot_target(CHAT)

        assert kind is None
        assert destination == ""
        assert "unknown" in error


# --------------------------------------------------------------------------- proactive routing


class TestProactivePushRouting:

    @pytest.mark.asyncio
    async def test_one_to_one_uses_batch_send_with_staff_id(self):
        adapter = _make_adapter(
            extra={"staff_id": STAFF}, response=_FakeResponse(payload={"processQueryKey": "pq-1"}))

        result = await adapter._proactive_push(CHAT, "**done**")

        assert result.success is True
        assert result.message_id == "pq-1"
        url, kwargs = adapter._http_client.calls[0]
        body = kwargs["json"]
        assert url.endswith("/v1.0/robot/oToMessages/batchSend")
        assert body["userIds"] == [STAFF]
        assert body["msgKey"] == "sampleMarkdown"

    @pytest.mark.asyncio
    async def test_group_uses_group_send_after_restart(self):
        first = _make_adapter()
        first._remember_staff_id(CHAT, STAFF, is_group=True)

        restarted = _make_adapter()
        result = await restarted._proactive_push(CHAT, "**done**")

        assert result.success is True
        url, kwargs = restarted._http_client.calls[0]
        assert url.endswith("/v1.0/robot/groupMessages/send")
        assert kwargs["json"]["openConversationId"] == CHAT

    @pytest.mark.asyncio
    async def test_group_failure_never_falls_back_to_dm(self):
        adapter = _make_adapter(response=_FakeResponse(status_code=400, text='{"code":"robot.not.found"}'))
        adapter._chat_types[CHAT] = "group"

        result = await adapter._proactive_push(CHAT, "group message")

        assert result.success is False
        assert len(adapter._http_client.calls) == 1
        assert adapter._http_client.calls[0][0].endswith("/groupMessages/send")

    @pytest.mark.asyncio
    async def test_unknown_target_returns_actionable_error_without_request(self):
        adapter = _make_adapter()

        result = await adapter._proactive_push(CHAT, "hello")

        assert result.success is False
        assert "chat type is unknown" in (result.error or "")
        assert adapter._http_client.calls == []

    @pytest.mark.asyncio
    async def test_rejected_staff_id_is_a_failure(self):
        adapter = _make_adapter(
            extra={"staff_id": STAFF}, response=_FakeResponse(payload={"invalidStaffIdList": [STAFF]}))

        result = await adapter._proactive_push(CHAT, "hello")

        assert result.success is False
        assert "rejected" in (result.error or "")


# --------------------------------------------------------------------------- local media


class TestMediaSending:

    @pytest.mark.asyncio
    async def test_image_uses_media_id_as_photo_url(self, tmp_path):
        image = tmp_path / "a.png"
        image.write_bytes(b"png")
        adapter = _make_adapter(extra={"staff_id": STAFF})
        adapter._upload_media = AsyncMock(return_value=("@media_id", None))

        result = await adapter.send_image_file(CHAT, str(image))

        assert result.success is True
        adapter._upload_media.assert_awaited_once_with(str(image), "image")
        url, kwargs = adapter._http_client.calls[0]
        body = kwargs["json"]
        assert url.endswith("/oToMessages/batchSend")
        assert body["msgKey"] == "sampleImageMsg"
        assert json.loads(body["msgParam"]) == {"photoURL": "@media_id"}

    @pytest.mark.asyncio
    async def test_caption_is_delivered_after_media(self, tmp_path):
        image = tmp_path / "a.png"
        image.write_bytes(b"png")
        adapter = _make_adapter(extra={"staff_id": STAFF})
        adapter._upload_media = AsyncMock(return_value=("@media_id", None))

        result = await adapter.send_image_file(
            CHAT, str(image), caption="Screenshot",
            metadata={"session_webhook": "https://dingtalk.example/hook"})

        assert result.success is True
        assert len(adapter._http_client.calls) == 2
        caption_url, caption_kwargs = adapter._http_client.calls[1]
        assert caption_url == "https://dingtalk.example/hook"
        assert caption_kwargs["json"]["markdown"]["text"] == "Screenshot"
        assert "caption_message_id" in result.raw_response

    @pytest.mark.asyncio
    async def test_document_rejects_extension_outside_the_whitelist(self, tmp_path):
        doc = tmp_path / "notes.md"
        doc.write_text("x", encoding="utf-8")
        adapter = _make_adapter(extra={"staff_id": STAFF})
        adapter._upload_media = AsyncMock()

        result = await adapter.send_document(CHAT, str(doc))

        assert result.success is False
        assert "xlsx/pdf/zip/rar/doc/docx" in (result.error or "")
        adapter._upload_media.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_document_in_whitelist_is_sent(self, tmp_path):
        doc = tmp_path / "report.pdf"
        doc.write_bytes(b"%PDF")
        adapter = _make_adapter(extra={"staff_id": STAFF})
        adapter._upload_media = AsyncMock(return_value=("@file_id", None))

        result = await adapter.send_document(CHAT, str(doc))

        assert result.success is True
        body = _request_body(adapter._http_client.calls[0])
        assert body["msgKey"] == "sampleFile"
        assert json.loads(body["msgParam"]) == {
            "mediaId": "@file_id", "fileName": "report.pdf", "fileType": "pdf"}

    @pytest.mark.asyncio
    async def test_oversized_media_is_rejected_before_upload(self, tmp_path, monkeypatch):
        big = tmp_path / "big.mp4"
        big.write_bytes(b"x")
        adapter = _make_adapter(extra={"staff_id": STAFF})
        adapter._upload_media = AsyncMock()
        monkeypatch.setattr(adapter, "MEDIA_LIMIT_BYTES", 0)

        result = await adapter.send_video(CHAT, str(big))

        assert result.success is False
        assert "20MB" in (result.error or "")
        adapter._upload_media.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_video_carries_millisecond_duration_and_cover(self, tmp_path):
        video = tmp_path / "clip.mp4"
        video.write_bytes(b"x")
        cover = tmp_path / "cover.jpg"
        cover.write_bytes(b"jpg")
        adapter = _make_adapter(extra={"staff_id": STAFF})
        adapter._upload_media = AsyncMock(side_effect=[("@video_id", None), ("@cover_id", None)])
        adapter._extract_cover = AsyncMock(return_value=str(cover))
        adapter._probe_video = AsyncMock(
            return_value={"duration": "24532", "width": "1280", "height": "704"})

        result = await adapter.send_video(CHAT, str(video))

        assert result.success is True
        body = _request_body(adapter._http_client.calls[0])
        assert body["msgKey"] == "sampleVideo"
        param = json.loads(body["msgParam"])
        assert param["duration"] == "24532"
        assert param["picMediaId"] == "@cover_id"
        assert param["videoMediaId"] == "@video_id"
        assert [call.args[1] for call in adapter._upload_media.await_args_list] == ["video", "image"]

    @pytest.mark.asyncio
    async def test_video_without_probe_fails_before_upload(self, tmp_path):
        video = tmp_path / "clip.mp4"
        video.write_bytes(b"x")
        adapter = _make_adapter(extra={"staff_id": STAFF})
        adapter._upload_media = AsyncMock()
        adapter._probe_video = AsyncMock(return_value=None)

        result = await adapter.send_video(CHAT, str(video))

        assert result.success is False
        assert "ffprobe" in (result.error or "")
        adapter._upload_media.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_video_without_cover_fails_before_upload(self, tmp_path):
        video = tmp_path / "clip.mp4"
        video.write_bytes(b"x")
        adapter = _make_adapter(extra={"staff_id": STAFF})
        adapter._upload_media = AsyncMock()
        adapter._probe_video = AsyncMock(
            return_value={"duration": "1000", "width": "10", "height": "10"})
        adapter._extract_cover = AsyncMock(return_value=None)

        result = await adapter.send_video(CHAT, str(video))

        assert result.success is False
        assert "ffmpeg" in (result.error or "")
        adapter._upload_media.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_video_rejects_non_mp4(self, tmp_path):
        video = tmp_path / "clip.mov"
        video.write_bytes(b"x")
        adapter = _make_adapter(extra={"staff_id": STAFF})
        adapter._upload_media = AsyncMock()

        result = await adapter.send_video(CHAT, str(video))

        assert result.success is False
        assert ".mp4" in (result.error or "")
        adapter._upload_media.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_upload_error_redacts_access_token(self, tmp_path):
        image = tmp_path / "a.png"
        image.write_bytes(b"png")
        adapter = _make_adapter()

        async def fail(*args, **kwargs):
            raise RuntimeError("POST https://oapi.dingtalk.com/media/upload?access_token=SECRET123 failed")

        adapter._http_client.post = fail

        media_id, error = await adapter._upload_media(str(image), "image")

        assert media_id is None
        assert "SECRET123" not in (error or "")
        assert "access_token=***" in (error or "")

    @pytest.mark.asyncio
    async def test_probe_video_converts_seconds_to_milliseconds(self, monkeypatch):
        import dingtalk_plugin.adapter as adapter_mod

        adapter = _make_adapter()
        monkeypatch.setattr(adapter_mod.shutil, "which", lambda _: "ffprobe")

        class _Proc:
            returncode = 0

            async def communicate(self):
                payload = {
                    "streams": [{"width": 1280, "height": 704}],
                    "format": {"duration": "24.532"},
                }
                return json.dumps(payload).encode("utf-8"), b""

        async def fake_exec(*args, **kwargs):
            return _Proc()

        monkeypatch.setattr(adapter_mod.asyncio, "create_subprocess_exec", fake_exec)

        assert await adapter._probe_video("clip.mp4") == {
            "duration": "24532", "width": "1280", "height": "704"}


# --------------------------------------------------------------------------- standalone / routing


class TestStandaloneAndPolicy:

    def test_live_sends_and_media_route_through_the_adapter(self):
        from dingtalk_plugin.register import _standalone_send_kwargs

        policy = _standalone_send_kwargs({"standalone_send"})["standalone_send"]

        assert policy.media_via_adapter is True
        assert policy.text_direct is False

    @pytest.mark.asyncio
    async def test_standalone_text_prefers_robot_api(self, monkeypatch):
        import dingtalk_plugin.adapter as adapter_mod

        class _FakeAdapter:
            def __init__(self):
                self.sent = []
                self._http_client = SimpleNamespace(aclose=AsyncMock())

            async def send(self, chat_id, content):
                self.sent.append((chat_id, content))
                return SendResult(success=True, message_id="robot-1")

        fake = _FakeAdapter()
        monkeypatch.setattr(adapter_mod, "_standalone_robot_adapter", lambda pconfig, httpx: fake)

        result = await adapter_mod._standalone_send(SimpleNamespace(extra={}), CHAT, "hello")

        assert result["success"] is True
        assert result["message_id"] == "robot-1"
        assert fake.sent == [(CHAT, "hello")]
        fake._http_client.aclose.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_standalone_media_uses_robot_adapter(self, monkeypatch, tmp_path):
        import dingtalk_plugin.adapter as adapter_mod

        image = tmp_path / "a.png"
        image.write_bytes(b"png")

        class _FakeAdapter:
            def __init__(self):
                self._http_client = SimpleNamespace(aclose=AsyncMock())
                self.send_image_file = AsyncMock(return_value=SendResult(success=True, message_id="img-1"))
                self.send = AsyncMock(return_value=SendResult(success=True, message_id="text-1"))

        fake = _FakeAdapter()
        monkeypatch.setattr(adapter_mod, "_standalone_robot_adapter", lambda pconfig, httpx: fake)

        result = await adapter_mod._standalone_send(
            SimpleNamespace(extra={}), CHAT, "caption", media_files=[(str(image), False)])

        assert result["success"] is True
        assert result["media_delivered"] is True
        assert result["message_id"] == "text-1"
        fake.send_image_file.assert_awaited_once_with(CHAT, str(image))
        fake.send.assert_awaited_once_with(CHAT, "caption")
        fake._http_client.aclose.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_standalone_media_without_robot_credentials_fails_explicitly(self, monkeypatch, tmp_path):
        import dingtalk_plugin.adapter as adapter_mod

        image = tmp_path / "a.png"
        image.write_bytes(b"png")
        monkeypatch.setattr(adapter_mod, "_standalone_robot_adapter", lambda pconfig, httpx: None)

        result = await adapter_mod._standalone_send(
            SimpleNamespace(extra={"webhook_url": "https://oapi.dingtalk.com/robot/send?access_token=x"}),
            CHAT, "", media_files=[(str(image), False)])

        assert "error" in result
        assert "media delivery needs" in result["error"]
