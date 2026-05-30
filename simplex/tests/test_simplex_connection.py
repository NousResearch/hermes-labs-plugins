"""The socket to the daemon: when the adapter counts as connected, and what a lost socket means for a command."""

import asyncio
import os
import subprocess
import sys

import pytest

from fake_daemon import FakeDaemon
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
