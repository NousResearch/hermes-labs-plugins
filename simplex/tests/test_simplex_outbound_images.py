"""Outbound photos: prepared off the event loop, with an upright preview."""

import asyncio
import base64
import io
import threading
from unittest.mock import AsyncMock

import pytest

from gateway.config import PlatformConfig
from simplex_plugin.adapter import SimplexAdapter

Image = pytest.importorskip("PIL.Image")


@pytest.mark.asyncio
async def test_preparing_a_photo_does_not_block_the_gateway(tmp_path, monkeypatch):
    photo = tmp_path / "photo.png"
    photo.write_bytes(b"x")
    adapter = SimplexAdapter(PlatformConfig(enabled=True, extra={"ws_url": "ws://127.0.0.1:1"}))
    adapter._send_items = AsyncMock()
    loop_ran = threading.Event()

    def prepare(path):
        assert loop_ran.wait(5), "the event loop stood still"
        return path, ""
    monkeypatch.setattr(adapter, "_prepare_image", prepare)
    asyncio.get_running_loop().call_later(0.05, loop_ran.set)

    await adapter.send_image_file("4", str(photo))
    adapter._send_items.assert_awaited_once()


def test_the_preview_of_a_rotated_phone_photo_is_upright(tmp_path):
    exif = Image.Exif()
    exif[0x0112] = 6  # Orientation: turn 90 degrees to view
    for name in ("photo.jpg", "photo.webp"):
        Image.new("RGB", (80, 40), "red").save(tmp_path / name, exif=exif)
        path, preview = SimplexAdapter._prepare_image(str(tmp_path / name))
        assert Image.open(io.BytesIO(base64.b64decode(preview.partition(",")[2]))).size == (40, 80)
    assert Image.open(path).size == (40, 80)  # the PNG made from the .webp
