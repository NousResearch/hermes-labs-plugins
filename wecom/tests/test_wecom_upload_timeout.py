"""Media upload frames get their own (longer, env-tunable) timeout, not the 15 s control-command window."""

from unittest.mock import AsyncMock

import pytest

from gateway.config import PlatformConfig


def _adapter():
    from wecom_plugin.adapter import WeComAdapter

    adapter = WeComAdapter(PlatformConfig(enabled=True))
    adapter._send_request = AsyncMock(
        side_effect=lambda cmd, body, timeout=None: {"errcode": 0, "body": {"upload_id": "up-1", "media_id": "m-1", "type": "file"}}
    )
    return adapter


@pytest.mark.asyncio
async def test_upload_frames_use_the_media_upload_timeout():
    from wecom_plugin.adapter import REQUEST_TIMEOUT_SECONDS

    adapter = _adapter()

    await adapter._upload_media_bytes(b"x" * 1024, "file", "report.xlsx")

    calls = adapter._send_request.await_args_list
    assert len(calls) == 3  # init, one chunk, finish
    for call in calls:
        assert call.kwargs["timeout"] == 120.0
        assert call.kwargs["timeout"] > REQUEST_TIMEOUT_SECONDS


@pytest.mark.asyncio
async def test_upload_timeout_is_tunable_from_the_environment(monkeypatch):
    monkeypatch.setenv("HERMES_WECOM_MEDIA_UPLOAD_TIMEOUT_SECONDS", "300")
    adapter = _adapter()

    await adapter._upload_media_bytes(b"x" * 1024, "file", "report.xlsx")

    assert {call.kwargs["timeout"] for call in adapter._send_request.await_args_list} == {300.0}


@pytest.mark.asyncio
async def test_send_media_message_keeps_the_default_timeout():
    adapter = _adapter()

    await adapter._send_media_message("chat-1", "file", "m-1")

    assert "timeout" not in adapter._send_request.await_args.kwargs
