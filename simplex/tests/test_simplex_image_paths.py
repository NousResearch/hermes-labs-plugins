"""Which file an image path or ``file://`` URL names."""

import pytest

from gateway.config import PlatformConfig
from gateway.platforms.base import SendResult
from simplex_plugin.adapter import SimplexAdapter


@pytest.fixture
def adapter():
    adapter = SimplexAdapter(PlatformConfig(enabled=True, extra={"ws_url": "ws://127.0.0.1:1"}))
    adapter.sent = []

    async def capture(_chat_id, items, _error):
        adapter.sent.append(items[0]["filePath"])
        return SendResult(success=True)
    adapter._send_items = capture
    adapter._prepare_image = lambda path: (path, "")
    return adapter


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["100%25.png", "a%20b.png", "a b#1.png"])
async def test_a_file_name_is_not_decoded_as_a_url(adapter, tmp_path, name):
    image = tmp_path / name
    image.write_bytes(b"x")
    assert (await adapter.send_image_file("4", str(image))).success
    assert (await adapter.send_image("4", image.as_uri())).success
    assert [open(path, "rb").read() for path in adapter.sent] == [b"x", b"x"]


@pytest.mark.asyncio
async def test_a_windows_file_url_names_the_drive(adapter):
    seen = []

    async def capture(_chat_id, path, caption=None):
        seen.append(path)
        return SendResult(success=True)
    adapter.send_image_file = capture
    for url in ("file:///C:/My%20Pictures/x.png", "file://C:/x.png", "file:///srv/x.png"):
        await adapter.send_image("4", url)
    assert seen == ["C:/My Pictures/x.png", "C:/x.png", "/srv/x.png"]
