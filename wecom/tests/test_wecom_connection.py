"""The real adapter over a real socket against a local stand-in for WeCom's gateway (``fake_wecom.py``)."""

import asyncio
import contextlib
import importlib.util
from pathlib import Path

import pytest
import pytest_asyncio

from gateway.config import PlatformConfig

_spec = importlib.util.spec_from_file_location("fake_wecom", Path(__file__).with_name("fake_wecom.py"))
fake_wecom = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fake_wecom)


async def _until(condition, timeout=10.0):
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.01)


@pytest_asyncio.fixture
async def server():
    server = fake_wecom.FakeWeCom()
    server.url = await server.start()
    yield server
    await server.close()


@contextlib.asynccontextmanager
async def _connected(server):
    from wecom_plugin.adapter import WeComAdapter

    adapter = WeComAdapter(PlatformConfig(enabled=True, extra={
        "bot_id": "bot", "secret": "secret", "websocket_url": server.url,
        "dm_policy": "allowlist", "allow_from": ["*"], "group_policy": "open"}))
    adapter.events = []

    async def handle_message(event):
        adapter.events.append(event)

    adapter.handle_message = handle_message
    assert await adapter.connect(), adapter.fatal_error_message
    try:
        yield adapter
    finally:
        await adapter.disconnect()


@pytest_asyncio.fixture
async def adapter(server, monkeypatch):
    import wecom_plugin.adapter as wecom_module

    monkeypatch.setattr(wecom_module, "RECONNECT_BACKOFF", [0.05])
    async with _connected(server) as adapter:
        yield adapter


@pytest.mark.asyncio
async def test_a_message_refused_with_846609_goes_out_once_after_a_reconnect(server, adapter, tmp_path):
    server.drop_subscription = True  # the socket and its pings stay alive, every send is refused
    result = await adapter.send("u1", "hello")
    assert result.success, result.error
    assert server.delivered == [("u1", "markdown", "hello")]

    # A second loss within the minute does not force another reconnect; core may send that message again.
    server.drop_subscription = True
    result = await adapter.send("u1", "again")
    assert (result.success, result.retryable, len(server.subscribed_at)) == (False, True, 2)

    adapter._last_forced_reconnect_at = None
    report = tmp_path / "report.txt"
    report.write_text("a report")
    result = await adapter.send_document("u1", str(report))
    assert result.success, result.error
    assert server.delivered[1:] == [("u1", "file", "media-1")]


@pytest.mark.asyncio
@pytest.mark.parametrize("cause", ["timeout", "connection lost"])
async def test_a_message_without_an_acknowledgement_is_never_sent_again(server, adapter, monkeypatch, cause):
    if cause == "timeout":
        request = adapter._request
        monkeypatch.setattr(adapter, "_request", lambda cmd, req_id, body, timeout: request(cmd, req_id, body, 0.2))
    server.silent = True
    sending = asyncio.create_task(adapter._send_with_retry("u1", "hello"))
    await server.received.wait()
    if cause == "connection lost":
        await server.current.close()
    result = await asyncio.wait_for(sending, 10)
    assert not result.success and not result.retryable
    assert server.messages == 1


@pytest.mark.asyncio
async def test_a_group_known_before_a_reconnect_still_gets_files_and_messages(server, adapter, tmp_path):
    await server.push_text("g1", "hi", req_id="before", group=True)
    await _until(lambda: "g1" in adapter._last_chat_req_ids)
    await server.current.close()
    await _until(lambda: len(server.subscribed_at) == 2 and adapter._ws is not None and not adapter._ws.closed)
    report = tmp_path / "report.txt"
    report.write_text("a report")
    result = await adapter.send_document("g1", str(report))
    assert result.success, result.error
    result = await adapter.send("g1", "hello group")
    assert result.success, result.error
    assert server.delivered == [("g1", "file", "media-1"), ("g1", "markdown", "hello group")]


@pytest.mark.asyncio
async def test_a_file_sent_during_a_reconnect_does_not_use_the_old_reply_id(server, adapter, tmp_path):
    await server.push_text("u1", "the report please", req_id="before")
    await _until(lambda: "u1" in adapter._last_chat_req_ids)
    report = tmp_path / "report.txt"
    report.write_text("a report")
    await server.current.close()
    await _until(lambda: adapter._ws is None or adapter._ws.closed)
    result = await adapter.send_document("u1", str(report))
    assert result.success, result.error
    assert server.delivered == [("u1", "file", "media-1")]


@pytest.mark.asyncio
async def test_a_send_in_progress_ends_when_the_adapter_disconnects(server, adapter):
    server.silent = True
    sending = asyncio.create_task(adapter.send("u1", "hello"))
    await server.received.wait()
    await adapter.disconnect()
    with pytest.raises(RuntimeError, match="shutting down"):
        await asyncio.wait_for(sending, 5)


@pytest.mark.asyncio
async def test_two_gateways_stop_kicking_each_other(server, adapter, monkeypatch):
    import wecom_plugin.adapter as wecom_module

    monkeypatch.setattr(wecom_module, "TAKEOVER_BACKOFF", [0.2, 60])
    adapter._subscribed_at -= 3600  # connected for a while
    async with _connected(server) as other:
        other._subscribed_at -= 3600
        # Each comes back once after the short wait; the first to be kicked right after its return then stays away.
        await _until(lambda: len(server.subscribed_at) == 4)
        await asyncio.sleep(1)
        assert len(server.subscribed_at) == 4
        assert (await other.send("u1", "from the other gateway")).success


@pytest.mark.asyncio
async def test_a_bot_held_by_another_gateway_process_is_not_taken_over(server, monkeypatch):
    from wecom_plugin.adapter import WeComAdapter, _standalone_send

    held = {"pid": 4242, "hermes_home": "/another/home"}
    monkeypatch.setattr("gateway.status.acquire_scoped_lock", lambda scope, identity, metadata=None: (False, held))
    config = PlatformConfig(enabled=True, extra={"bot_id": "bot", "secret": "secret", "websocket_url": server.url})
    gateway = WeComAdapter(config)
    assert not await gateway.connect()
    assert gateway.fatal_error_code == "wecom-bot-id_lock" and "4242" in gateway.fatal_error_message
    assert server.subscribed_at == []

    # `hermes send` keeps working next to a running gateway, which comes back after the takeover.
    assert (await _standalone_send(config, "u1", "hello")).get("success")
    assert server.delivered == [("u1", "markdown", "hello")]
