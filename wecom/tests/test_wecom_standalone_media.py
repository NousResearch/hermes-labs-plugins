"""Standalone MEDIA delivery for WeCom (#153045).

Core routes a media send with no live gateway to ``standalone_sender_fn`` with ``media_files`` /
``force_document``. ``_send_via`` used to call only ``adapter.send``, so the text landed and the
attachment was dropped while the send reported success.
"""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from gateway.platforms.base import SendResult
from wecom_plugin import adapter as wecom


class _FakeAdapter:
    _ws_url = "wss://wecom.invalid"

    def __init__(self, fail_method=None):
        self.calls = []
        self.fail_method = fail_method

    async def send(self, chat_id, content, **kwargs):
        return self._record("send", chat_id, content)

    async def send_image_file(self, chat_id, path, **kwargs):
        return self._record("send_image_file", chat_id, path)

    async def send_document(self, chat_id, path, **kwargs):
        return self._record("send_document", chat_id, path)

    async def send_voice(self, chat_id, path, **kwargs):
        return self._record("send_voice", chat_id, path)

    async def send_video(self, chat_id, path, **kwargs):
        return self._record("send_video", chat_id, path)

    def _record(self, method, chat_id, value):
        self.calls.append((method, chat_id, value))
        if method == self.fail_method:
            return SendResult(success=False, error="upload rejected")
        return SendResult(success=True, message_id=f"m-{method}")


@pytest.fixture
def fake_live_adapter(monkeypatch):
    def use(adapter):
        from gateway.outbound import senders

        monkeypatch.setattr(senders, "_live_adapter", lambda platform, *a, **kw: (None, adapter))

    return use


@pytest.mark.asyncio
async def test_an_image_rides_its_native_method(tmp_path, fake_live_adapter):
    image = tmp_path / "shot.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\n")
    fake = _FakeAdapter()
    fake_live_adapter(fake)

    result = await wecom._standalone_send(None, "chat-1", "hello", media_files=[(str(image), False)])

    assert result["success"] is True
    assert fake.calls == [("send", "chat-1", "hello"), ("send_image_file", "chat-1", str(image))]


@pytest.mark.asyncio
async def test_force_document_sends_the_same_file_as_a_document(tmp_path, fake_live_adapter):
    image = tmp_path / "shot.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\n")
    fake = _FakeAdapter()
    fake_live_adapter(fake)

    result = await wecom._standalone_send(
        None, "chat-1", "hello", media_files=[(str(image), False)], force_document=True)

    assert result["success"] is True
    assert [call[0] for call in fake.calls] == ["send", "send_document"]


@pytest.mark.asyncio
async def test_a_voice_note_sends_without_a_text_bubble(tmp_path, fake_live_adapter):
    voice = tmp_path / "note.ogg"
    voice.write_bytes(b"OggS")
    fake = _FakeAdapter()
    fake_live_adapter(fake)

    result = await wecom._standalone_send(None, "chat-1", "", media_files=[(str(voice), True)])

    assert result["success"] is True
    assert fake.calls == [("send_voice", "chat-1", str(voice))]


@pytest.mark.asyncio
async def test_a_failed_upload_is_reported_instead_of_dropped(tmp_path, fake_live_adapter):
    image = tmp_path / "shot.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\n")
    fake = _FakeAdapter(fail_method="send_image_file")
    fake_live_adapter(fake)

    result = await wecom._standalone_send(None, "chat-1", "hello", media_files=[(str(image), False)])

    assert "success" not in result
    assert "media send failed" in result["error"]
    assert "upload rejected" in result["error"]


@pytest.mark.asyncio
async def test_a_text_only_send_stays_unchanged(fake_live_adapter):
    fake = _FakeAdapter()
    fake_live_adapter(fake)

    result = await wecom._standalone_send(None, "chat-1", "hello")

    assert result["success"] is True
    assert fake.calls == [("send", "chat-1", "hello")]
