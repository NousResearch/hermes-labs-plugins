"""A password the server accepted before and now refuses (it restarts, its accounts are away) is retried by the gateway's
own queue, slowly; one it never accepted is not."""

import asyncio
import importlib
import time

import pytest

from gateway.config import GatewayConfig, Platform, PlatformConfig

irc = importlib.import_module("irc_plugin.adapter")


class Server:
    def __init__(self):
        self.accepts, self.logins, self.writers = True, 0, []

    async def __aenter__(self):
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *exc):
        self.drop()
        self._server.close()

    def drop(self):
        for writer in self.writers:
            writer.close()

    async def _serve(self, reader, writer):
        self.writers.append(writer)
        while line := (await reader.readline()).decode().strip():
            if line.startswith("USER "):
                self.logins += 1
                writer.write(b":srv 001 hermes :Welcome\r\n" if self.accepts else
                             b":srv 464 * :Password incorrect\r\nERROR :Closing link\r\n")
                if not self.accepts:
                    writer.close()
                    return


@pytest.fixture
def gateway(monkeypatch, tmp_path):
    from gateway.platform_registry import PlatformEntry, platform_registry
    from gateway.run import GatewayRunner

    monkeypatch.setattr("gateway.status.acquire_scoped_lock", lambda scope, identity, metadata=None: (True, None))
    monkeypatch.setattr(irc, "_accepted_logins", set(), raising=False)
    kwargs = importlib.import_module("irc_plugin.register").platform_kwargs()
    platform_registry.register(PlatformEntry(source="plugin", **kwargs))

    def build(server, password="pw"):
        config = PlatformConfig(enabled=True, extra={
            "server": "127.0.0.1", "port": server.port, "use_tls": False, "nickname": "hermes", "channel": "#x",
            "server_password": password})
        return GatewayRunner(GatewayConfig(platforms={Platform("irc"): config})), config
    return build


async def _until(check):
    async with asyncio.timeout(10):
        while not check():
            await asyncio.sleep(0.02)


@pytest.mark.plugin_registry
@pytest.mark.asyncio
async def test_a_working_login_refused_after_a_drop_comes_back_and_never_in_a_tight_loop(gateway):
    async with Server() as server:
        runner, config = gateway(server)
        platform = Platform("irc")
        adapter = runner._create_adapter(platform, config)
        runner._wire_adapter_handlers(adapter)
        assert await adapter.connect() is True
        runner.adapters[platform] = adapter
        server.accepts = False
        server.drop()
        await _until(lambda: platform in runner._failed_platforms)
        waits = []
        for attempt in range(1, 8):
            due = runner._failed_platforms[platform]["next_retry"] if attempt > 1 else time.monotonic() + 600
            await runner._reconnect_failed_platform(platform, due)
            info = runner._failed_platforms[platform]  # still queued
            waits.append(round(info["next_retry"] - time.monotonic()))
            await runner._reconnect_failed_platform(platform, info["next_retry"] - 1)  # not due: no login
            assert server.logins == 1 + attempt
        assert waits[0] >= 29 and waits == sorted(waits) and 299 <= waits[-1] <= 300
        from gateway.status import read_runtime_status

        def shown():  # written in the background
            entry = ((read_runtime_status() or {}).get("platforms") or {}).get("irc") or {}
            return entry.get("state") == "retrying" and "accepted earlier" in (entry.get("error_message") or "")
        await _until(shown)
        server.accepts = True
        await runner._reconnect_failed_platform(platform, runner._failed_platforms[platform]["next_retry"])
        assert platform in runner.adapters and platform not in runner._failed_platforms
        await runner.adapters[platform].disconnect()


@pytest.mark.plugin_registry
@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["never-accepted", "changed-password"])
async def test_a_password_the_server_never_accepted_still_stops(gateway, case):
    async with Server() as server:
        if case == "changed-password":
            runner, config = gateway(server, "old")
            first = runner._create_adapter(Platform("irc"), config)
            assert await first.connect() is True
            await first.disconnect()
        server.accepts = False
        runner, config = gateway(server, "new")
        adapter = runner._create_adapter(Platform("irc"), config)
        assert await adapter.connect(is_reconnect=True) is False  # the queue's flag alone proves nothing
        assert (adapter.fatal_error_code, adapter.fatal_error_retryable) == ("auth_rejected", False)
