"""A connection that dies must reach the gateway's reconnect path, against real sockets on loopback."""

import asyncio
import importlib

import pytest

from gateway.config import PlatformConfig

irc = importlib.import_module("irc_plugin.adapter")


class Server:
    """Answers the login; ``mute`` then stops answering without closing, like an evicted NAT mapping."""

    def __init__(self, *, mute=False, drop_after_welcome=False):
        self.mute, self.drop_after_welcome, self.lines, self.writers = mute, drop_after_welcome, [], []

    async def __aenter__(self):
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *exc):
        for writer in self.writers:
            writer.close()
        self._server.close()

    async def _serve(self, reader, writer):
        self.writers.append(writer)
        while line := (await reader.readline()).decode().strip():
            self.lines.append(line)
            if line.startswith("USER "):
                writer.write(b":srv 001 hermes :Welcome\r\n")
                if self.drop_after_welcome:
                    writer.close()
                    return
            elif line.startswith("PING ") and not self.mute:
                writer.write(f":srv PONG srv {line[5:]}\r\n".encode())


@pytest.fixture
def make(monkeypatch):
    monkeypatch.setattr("gateway.status.acquire_scoped_lock", lambda scope, identity, metadata=None: (True, None))
    monkeypatch.setattr(irc, "_IDLE_SECONDS", 0.2, raising=False)
    monkeypatch.setattr(irc, "_PONG_SECONDS", 0.2, raising=False)

    def build(server, **extra):
        adapter = irc.IRCAdapter(PlatformConfig(enabled=True, extra={
            "server": "127.0.0.1", "port": server.port, "use_tls": False, "nickname": "hermes", "channel": "#x",
            **extra}))
        adapter.lost = asyncio.Event()

        async def on_fatal(_adapter):
            adapter.lost.set()

        adapter.set_fatal_error_handler(on_fatal)
        return adapter

    return build


@pytest.mark.asyncio
async def test_a_silently_dead_connection_is_reported_for_reconnect(make):
    async with Server(mute=True) as server:
        adapter = make(server)
        assert await adapter.connect() is True
        await asyncio.wait_for(adapter.lost.wait(), 5)
        assert (adapter.fatal_error_code, adapter.fatal_error_retryable) == ("connection_lost", True)
        assert not adapter.is_connected
        # The teardown must not wait for the peer that is gone.
        await asyncio.wait_for(adapter.disconnect(), 2)


@pytest.mark.asyncio
async def test_a_quiet_but_answering_server_keeps_the_connection(make):
    async with Server() as server:
        adapter = make(server)
        assert await adapter.connect() is True
        await asyncio.sleep(1.2)
        assert adapter.is_connected and not adapter.lost.is_set()
        assert sum(line.startswith("PING ") for line in server.lines) >= 2
        await adapter.disconnect()


@pytest.mark.asyncio
async def test_a_connection_lost_right_after_the_welcome_is_not_called_connected(make, monkeypatch):
    real_sleep = asyncio.sleep
    monkeypatch.setattr(irc.asyncio, "sleep", lambda seconds: real_sleep(min(seconds, 0.3)))
    async with Server(drop_after_welcome=True) as server:
        adapter = make(server, nickserv_password="pw")
        assert await adapter.connect() is False
        assert (adapter.fatal_error_code, adapter.fatal_error_retryable) == ("connection_lost", True)


@pytest.mark.asyncio
async def test_the_bot_takes_its_name_back_once_it_is_free(make):
    """After a lost connection the server can still hold the old one, so the login lands on ``hermes_``."""
    held = True

    async def serve(reader, writer):
        nonlocal held
        registered = False
        while line := (await reader.readline()).decode().strip():
            if line.startswith("NICK "):
                wanted = line[5:]
                if held and wanted == "hermes":
                    writer.write(b":srv 433 * hermes :Nickname is already in use\r\n")
                elif registered:
                    writer.write(f":hermes_!u@h NICK :{wanted}\r\n".encode())
                else:
                    registered = True
                    writer.write(f":srv 001 {wanted} :Welcome\r\n".encode())
            elif line.startswith("JOIN "):
                writer.write(b"PING :one\r\n")
            elif line == "PONG :one":
                held = False
                writer.write(b"PING :two\r\n")

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    server_port = server.sockets[0].getsockname()[1]
    adapter = make(type("Port", (), {"port": server_port}))
    try:
        assert await adapter.connect() is True
        assert adapter._current_nick == "hermes_"
        async with asyncio.timeout(5):
            while adapter._current_nick != "hermes":
                await asyncio.sleep(0.02)
        assert adapter._nick_taken is False
    finally:
        await adapter.disconnect()
        server.close()
