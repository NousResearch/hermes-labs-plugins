"""The socket to the daemon: when the adapter counts as connected, and what a lost socket means for a command."""

import asyncio
import os
import subprocess
import sys

import pytest

import simplex_plugin.adapter as _simplex
from fake_daemon import FakeDaemon, wait_for
from gateway.config import PlatformConfig
from simplex_plugin.adapter import SimplexAdapter


def make_adapter(url):
    return SimplexAdapter(PlatformConfig(enabled=True, extra={"ws_url": url}))


@pytest.mark.asyncio
async def test_connected_means_a_send_goes_out():
    async with FakeDaemon() as daemon:
        adapter = make_adapter(daemon.url)
        assert await adapter.connect()
        try:
            assert (await adapter.send("4", "right away")).success
            await daemon.saw("/_send @4 ")
            assert daemon.connections == 1  # no probe socket that could swallow a queued event
        finally:
            await adapter.disconnect()
    assert await make_adapter(daemon.url).connect() is False  # the daemon is gone


@pytest.mark.asyncio
async def test_a_command_does_not_outwait_its_socket():
    async with FakeDaemon(reply=lambda cmd: None) as daemon:
        adapter = make_adapter(daemon.url)
        assert await adapter.connect()
        try:
            while adapter._ws is None:
                await asyncio.sleep(0.01)
            command = asyncio.create_task(adapter._send_command("/contacts"))
            await daemon.saw("/contacts")
            for ws in list(daemon.clients):
                await ws.close()
            assert await asyncio.wait_for(command, 5) is None
        finally:
            await adapter.disconnect()


@pytest.mark.asyncio
async def test_a_second_gateway_does_not_share_the_daemon():
    """The other gateway is a real process holding the lock; the daemon is free again once it is gone."""
    async with FakeDaemon() as daemon:
        other = subprocess.Popen(
            [sys.executable, "-c", "import sys, time\nfrom gateway.status import acquire_scoped_lock\n"
             "print(acquire_scoped_lock('simplex-daemon', sys.argv[1], {'owner_kind': 'process'})[0], flush=True)\n"
             "time.sleep(60)", daemon.url], stdout=subprocess.PIPE, text=True, env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)})
        try:
            assert (await asyncio.to_thread(other.stdout.readline)).strip() == "True"
            assert await make_adapter(daemon.url).connect() is False
            assert daemon.connections == 0
        finally:
            other.kill()
            other.wait()
        adapter = make_adapter(daemon.url)
        assert await adapter.connect()
        await adapter.disconnect()


@pytest.mark.asyncio
async def test_a_contact_picked_by_name_is_addressed_by_id(monkeypatch):
    """The real channel directory, fed by the adapter, turns the name into a target the daemon accepts."""
    from gateway.channel_directory import build_channel_directory, resolve_channel_name
    from gateway.config import Platform

    def reply(cmd):
        if cmd == "/contacts":
            return {"type": "contactsList", "contacts": [{"contactId": 4, "localDisplayName": "alice"}]}
        return {"type": "groupsList", "groups": []}

    async with FakeDaemon(reply=reply) as daemon:
        adapter = make_adapter(daemon.url)
        assert await adapter.connect()
        try:
            await build_channel_directory({Platform("simplex"): adapter})
        finally:
            await adapter.disconnect()
    assert resolve_channel_name("simplex", "alice") == "4"


def test_a_mistyped_batch_delay_does_not_keep_simplex_from_starting(monkeypatch):
    monkeypatch.setenv("HERMES_SIMPLEX_TEXT_BATCH_DELAY", "0.8s")
    assert make_adapter("ws://127.0.0.1:1")._text_batch_delay_seconds == 0.8


@pytest.mark.asyncio
async def test_a_file_that_finished_while_the_socket_was_down_is_delivered(tmp_path, monkeypatch):
    monkeypatch.setattr(_simplex, "WS_RETRY_DELAY_INITIAL", 0.01)
    report = tmp_path / "report.pdf"
    report.write_text("x")

    def item(**file):
        return {"chatInfo": {"type": "direct", "contact": {"contactId": 4, "localDisplayName": "alice"}},
                "chatItem": {"chatDir": {"type": "directRcv"}, "meta": {"itemTs": "2026-01-01T00:00:00Z"},
                             "content": {"type": "rcvMsgContent", "msgContent": {"type": "file", "text": "read this"}},
                             "file": {"fileId": 8, "fileName": "report.pdf", **file}}}

    def reply(cmd):
        done = item(fileSource={"filePath": str(report)}, fileStatus={"type": "rcvComplete"})
        return {"type": "fileTransferStatusXFTP", "data": [{}, done]} if cmd == "/fstatus 8" else None

    async with FakeDaemon(reply=reply) as daemon:
        adapter = make_adapter(daemon.url)
        adapter.set_authorization_check(lambda *_args: True)
        events = []

        async def capture(event):
            events.append(event)
        adapter.handle_message = capture
        assert await adapter.connect()
        try:
            await daemon.emit({"type": "newChatItems", "chatItems": [item(fileStatus={"type": "rcvInvitation"})]})
            await daemon.saw("/freceive 8")
            for ws in list(daemon.clients):  # the completion event is lost with the socket
                await ws.close()
            await wait_for(lambda: events)
            assert [(e.text, e.media_urls) for e in events] == [("read this", [str(report)])]
        finally:
            await adapter.disconnect()
