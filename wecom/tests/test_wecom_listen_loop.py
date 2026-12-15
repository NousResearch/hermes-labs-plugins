"""The listen loop reconnects when the websocket closes under it (NousResearch/hermes-agent#170468).

``_read_events`` returns without awaiting anything when its socket is already closed. If the listen loop
takes that return for a healthy read and calls it again, nothing ever awaits: the loop pins a core and
blocks the event loop, so the gateway stops sending and receiving and ignores SIGTERM. One failed
reconnect is enough to get there, because it leaves the closed socket in place.
"""

import asyncio
from types import SimpleNamespace

import pytest

from gateway.config import PlatformConfig


class _Socket:
    """A websocket stand-in. ``receive`` reports a server close and leaves the socket closed. Reading
    ``closed`` more than ``limit`` times raises CancelledError, which the listen loop returns on, so a
    loop that spins on a closed socket fails the assertions instead of hanging the run."""

    def __init__(self, *, closed=False, limit=50):
        self._closed = closed
        self._limit = limit
        self.checks = 0

    @property
    def closed(self):
        self.checks += 1
        if self.checks > self._limit:
            raise asyncio.CancelledError
        return self._closed

    async def receive(self):
        import wecom_plugin.adapter as wecom_module

        self._closed = True
        return SimpleNamespace(type=wecom_module.aiohttp.WSMsgType.CLOSE, data=None)


class _Reconnected:
    """The socket a successful reconnect opens. Its first read ends the test."""

    closed = False

    async def receive(self):
        raise asyncio.CancelledError


def _running_adapter(monkeypatch, socket, outcomes):
    """A running adapter reading *socket*. ``asyncio.sleep`` returns at once and records its delay, and
    each ``_open_connection`` takes the next of *outcomes*: an exception to raise, or the new socket.
    Returns the adapter, the delays slept and the number of reconnects tried."""
    import wecom_plugin.adapter as wecom_module
    from wecom_plugin.adapter import WeComAdapter

    adapter = WeComAdapter(PlatformConfig(enabled=True))
    adapter._ws = socket
    adapter._running = True
    sleeps, opened = [], []

    async def fake_sleep(delay):
        sleeps.append(delay)

    async def fake_open_connection():
        opened.append(True)
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        adapter._ws = outcome

    monkeypatch.setattr(wecom_module.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(adapter, "_open_connection", fake_open_connection)
    return adapter, sleeps, opened


@pytest.mark.asyncio
async def test_a_socket_closed_before_the_read_goes_to_the_reconnect_backoff(monkeypatch):
    from wecom_plugin.adapter import RECONNECT_BACKOFF

    closed = _Socket(closed=True)
    adapter, sleeps, opened = _running_adapter(monkeypatch, closed, [_Reconnected()])

    await adapter._listen_loop()

    assert sleeps == [RECONNECT_BACKOFF[0]]
    assert len(opened) == 1
    # Fixed, each pass reads `closed` once before it reconnects; the spinning loop reads it until the limit.
    assert closed.checks < 5, "the loop kept reading a closed socket"


@pytest.mark.asyncio
async def test_a_failed_reconnect_waits_for_the_next_backoff_step(monkeypatch):
    # The report's chain: the server closes the socket, the reconnect fails during auth and leaves the
    # closed socket in place, and the loop must try again after the next delay.
    from wecom_plugin.adapter import RECONNECT_BACKOFF

    outcomes = [RuntimeError("WebSocket closed during authentication (errcode=846604)"), _Reconnected()]
    adapter, sleeps, opened = _running_adapter(monkeypatch, _Socket(), outcomes)

    await adapter._listen_loop()

    assert sleeps == RECONNECT_BACKOFF[:2]
    assert len(opened) == 2


@pytest.mark.asyncio
async def test_a_socket_closed_between_frames_goes_to_the_reconnect_backoff(monkeypatch):
    # The socket closes while a frame is handled (aiohttp's heartbeat, or another task closing it), so the
    # read loop ends without a close frame while the adapter is still running.
    import wecom_plugin.adapter as wecom_module
    from wecom_plugin.adapter import RECONNECT_BACKOFF

    class ClosesDuringFrame(_Socket):
        async def receive(self):
            return SimpleNamespace(type=wecom_module.aiohttp.WSMsgType.TEXT, data="{}")

    socket = ClosesDuringFrame()
    adapter, sleeps, opened = _running_adapter(monkeypatch, socket, [_Reconnected()])

    async def closed_meanwhile(data, is_binary):
        socket._closed = True

    monkeypatch.setattr(adapter, "_handle_frame", closed_meanwhile)

    await adapter._listen_loop()

    assert sleeps == [RECONNECT_BACKOFF[0]]
    assert len(opened) == 1


@pytest.mark.asyncio
async def test_a_stop_during_the_read_ends_the_loop_without_a_reconnect(monkeypatch):
    # A server kick (disconnected_event) or disconnect() clears _running, and the read loop returns: that
    # return is the stop, not a closed socket.
    import wecom_plugin.adapter as wecom_module

    class OneFrame:
        closed = False

        async def receive(self):
            return SimpleNamespace(type=wecom_module.aiohttp.WSMsgType.TEXT, data="{}")

    adapter, sleeps, opened = _running_adapter(monkeypatch, OneFrame(), [])

    async def kicked(data, is_binary):
        adapter._running = False

    monkeypatch.setattr(adapter, "_handle_frame", kicked)

    await adapter._listen_loop()

    assert sleeps == []
    assert opened == []
