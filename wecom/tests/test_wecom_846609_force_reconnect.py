"""Contract tests for 846609 forced WS reconnect (subscription-lost recovery).

846609 = WeCom server dropped the send subscription while the WS stays alive
(pings keep answering). The adapter must close the WS so _listen_loop
re-subscribes within seconds, instead of waiting for a server-side close
(observed in production: 3-minute outage, two deliveries lost).

Guards under test: 60s cooldown, 300s post-kick suppression, no-op on other
errcodes / already-closed sockets, stale req_id purge preserved.
"""

from __future__ import annotations

import asyncio
import time

import pytest

from wecom_plugin.adapter import WeComAdapter
from wecom_plugin.streaming import STREAM_NOT_SUBSCRIBED_ERRCODE


class _FakeWS:
    def __init__(self, closed: bool = False):
        self.closed = closed
        self.close_calls = 0

    async def close(self):
        self.close_calls += 1
        self.closed = True


def _adapter(ws) -> WeComAdapter:
    from gateway.config import Platform
    a = object.__new__(WeComAdapter)  # same construction trick the core tests use
    a.platform = Platform("wecom")  # name property reads platform.value.title()
    a._ws = ws
    a._last_chat_req_ids = {"chat": "req-old"}
    a._reply_req_ids = {"msg": "req-old"}
    a._running = True
    a._last_forced_reconnect_at, a._kicked_at = 0.0, 0.0  # mirrors __init__ (see nit on PR #140)
    return a


def _run(coro):
    return asyncio.run(coro)


def test_846609_closes_ws_and_clears_stale_state():
    ws = _FakeWS()
    a = _adapter(ws)
    _run(a._force_reconnect_on_stale_subscription(STREAM_NOT_SUBSCRIBED_ERRCODE))
    assert ws.close_calls == 1, "846609 must force-close the WS so _listen_loop re-subscribes"
    assert a._last_chat_req_ids == {} and a._reply_req_ids == {}
    assert getattr(a, "_last_forced_reconnect_at", 0) > 0


def test_cooldown_blocks_second_forced_close():
    ws1 = _FakeWS()
    a = _adapter(ws1)
    _run(a._force_reconnect_on_stale_subscription(STREAM_NOT_SUBSCRIBED_ERRCODE))
    ws2 = _FakeWS()  # fresh open socket: only the cooldown may stop the second close
    a._ws = ws2
    _run(a._force_reconnect_on_stale_subscription(STREAM_NOT_SUBSCRIBED_ERRCODE))
    assert ws2.close_calls == 0, "second 846609 inside the 60s cooldown must not close again"


def test_cooldown_expires():
    ws = _FakeWS()
    a = _adapter(ws)
    a._last_forced_reconnect_at = time.monotonic() - 61.0
    _run(a._force_reconnect_on_stale_subscription(STREAM_NOT_SUBSCRIBED_ERRCODE))
    assert ws.close_calls == 1, "after the cooldown a new 846609 must force-close again"


def test_recent_server_kick_suppresses_forced_close():
    ws = _FakeWS()
    a = _adapter(ws)
    a._kicked_at = time.monotonic()  # duplicate-instance guard: never fight a kick
    _run(a._force_reconnect_on_stale_subscription(STREAM_NOT_SUBSCRIBED_ERRCODE))
    assert ws.close_calls == 0
    assert a._last_chat_req_ids == {}, "stale-state purge still happens on kick suppression"


def test_old_kick_does_not_suppress():
    ws = _FakeWS()
    a = _adapter(ws)
    a._kicked_at = time.monotonic() - 301.0
    _run(a._force_reconnect_on_stale_subscription(STREAM_NOT_SUBSCRIBED_ERRCODE))
    assert ws.close_calls == 1


def test_other_errcode_is_noop():
    ws = _FakeWS()
    a = _adapter(ws)
    _run(a._force_reconnect_on_stale_subscription(846607))  # rate limit, not subscription loss
    assert ws.close_calls == 0
    assert a._last_chat_req_ids == {"chat": "req-old"}, "non-846609 must not purge req_ids"


def test_already_closed_ws_is_noop():
    ws = _FakeWS(closed=True)
    a = _adapter(ws)
    _run(a._force_reconnect_on_stale_subscription(STREAM_NOT_SUBSCRIBED_ERRCODE))
    assert ws.close_calls == 0, "listen loop already reconnecting; do not double-close"


def test_none_ws_is_noop():
    a = _adapter(None)
    _run(a._force_reconnect_on_stale_subscription(STREAM_NOT_SUBSCRIBED_ERRCODE))  # must not raise


def test_close_failure_is_swallowed():
    class _RaiseWS(_FakeWS):
        async def close(self):
            self.close_calls += 1
            raise RuntimeError("boom")

    ws = _RaiseWS()
    a = _adapter(ws)
    _run(a._force_reconnect_on_stale_subscription(STREAM_NOT_SUBSCRIBED_ERRCODE))
    assert ws.close_calls == 1  # exception swallowed, listen loop left to recover


def test_read_events_raises_when_ws_closed_locally_mid_frame():
    """A forced close landing while a frame is handled must surface as an error, else
    _listen_loop re-enters _read_events with no await and spins the event loop."""
    import aiohttp

    class _Msg:
        type, data = aiohttp.WSMsgType.TEXT, "{}"

    ws = _FakeWS()
    a = _adapter(ws)

    async def receive():
        return _Msg()

    async def handle_frame(data, is_binary):
        await ws.close()

    ws.receive, a._handle_frame = receive, handle_frame
    with pytest.raises(RuntimeError):
        _run(asyncio.wait_for(a._read_events(), 1))
