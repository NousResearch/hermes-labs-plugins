"""A refused image upload that falls back to the URL as text is not a delivered image.

hermes-agent faeb5b2b (the #160210 class) made every core adapter's URL-as-text fallback mark its
SendResult ``link_fallback``. WeCom had left core by then, so its own fallback still counted as a
delivered image and a WeCom turn whose only image upload was refused ended as delivered.
"""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from gateway.config import PlatformConfig
from gateway.platforms.base import SendResult
from wecom_plugin.adapter import WeComAdapter

URL = "https://example.com/cat.png"


@pytest.mark.asyncio
async def test_a_refused_image_upload_sent_as_a_link_is_not_a_delivered_image():
    adapter = WeComAdapter(PlatformConfig(enabled=True))
    adapter._send_media_source = AsyncMock(return_value=SendResult(success=False, error="upload refused"))
    adapter.send = AsyncMock(return_value=SendResult(success=True, message_id="text"))

    sent = await adapter.send_image("chat", URL, "cat")
    batch = await adapter.send_multiple_images("chat", [(URL, "cat")])

    assert sent.success is True  # the link itself went out
    assert sent.link_fallback is True
    adapter.send.assert_awaited_with(chat_id="chat", content=f"cat\n{URL}", reply_to=None)
    assert batch.success is False
