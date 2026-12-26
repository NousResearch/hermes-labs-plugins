"""#24851 — DingTalk stream reconnect loop must not storm on a persistent error."""

import asyncio
import logging
from unittest.mock import MagicMock, patch

import pytest


def _adapter():
    from gateway.config import Platform
    from dingtalk_plugin.adapter import DingTalkAdapter

    adapter = DingTalkAdapter.__new__(DingTalkAdapter)
    adapter.platform = Platform("dingtalk")
    adapter._running = True
    adapter._stream_client = MagicMock()
    adapter._stream_task = None
    adapter._fatal_error_handler = None
    return adapter


@pytest.mark.asyncio
async def test_repeated_identical_error_trips_breaker_and_stays_silent(caplog):
    adapter = _adapter()
    count = 0
    sleeps = []

    async def fake_start():
        nonlocal count
        count += 1
        if count > 20:
            adapter._running = False
            return
        raise ConnectionError("boom")

    async def fake_sleep(secs, *a, **k):
        sleeps.append(secs)

    adapter._stream_client.start = fake_start
    with caplog.at_level(logging.WARNING), patch("asyncio.sleep", new=fake_sleep):
        await adapter._run_stream()
    trips = 5  # RECONNECT_CIRCUIT_BREAKER_TRIPS
    records = [r for r in caplog.records if "Stream client error" in r.getMessage()]
    assert len(records) <= trips + 1, [r.getMessage() for r in records]
    assert sleeps[trips:] == [300] * (len(sleeps) - trips), sleeps


@pytest.mark.asyncio
async def test_real_sdk_start_with_issue_type_error_is_bounded_and_fatal(caplog):
    """#24851 proper: websockets is *off* the pin, so only a reinstall can fix it → fatal."""
    dingtalk_stream = pytest.importorskip("dingtalk_stream")
    import websockets.exceptions  # noqa: F401 -- loaded so the SDK's except clause resolves it (#24851)

    adapter = _adapter()
    client = dingtalk_stream.DingTalkStreamClient(dingtalk_stream.Credential("id", "secret"))
    client.open_connection = lambda: {"endpoint": "wss://example.invalid", "ticket": "t"}
    adapter._stream_client = client

    def bad_connect(uri):
        raise TypeError("'coroutine' object does not support the asynchronous context manager protocol")

    real_sleep = asyncio.sleep

    async def fast_sleep(secs, *a, **k):
        await real_sleep(0)

    with caplog.at_level(logging.INFO), \
            patch.object(dingtalk_stream.stream.websockets, "connect", bad_connect), \
            patch("dingtalk_plugin.adapter._installed_websockets_major", return_value=16), \
            patch("asyncio.sleep", new=fast_sleep):
        try:
            await asyncio.wait_for(adapter._run_stream(), timeout=2.0)
        except TimeoutError:
            pass
    sdk = [r for r in caplog.records if r.name == "dingtalk_stream.client"]
    assert len(sdk) <= 5, len(sdk)
    assert getattr(adapter, "_fatal_error_code", None) == "dingtalk_stream_error"
    assert adapter._fatal_error_retryable is False  # reinstall + restart only; no gateway reconnect churn


@pytest.mark.asyncio
async def test_sdk_incompat_from_another_plugins_shim_is_not_fatal(caplog):
    """Same TypeError, but on-pin websockets: another plugin replaced ``websockets.connect``.

    hermes-official-plugins#886 — the Feishu adapter used to assign a dispatcher returning a
    coroutine onto the shared module. That is not a reinstall-only failure, so the adapter must
    keep the stream loop alive (and recover by itself once the other shim is gone).
    """
    import websockets.exceptions  # noqa: F401 -- loaded so the SDK's except clause resolves it (#24851)

    dingtalk_stream = pytest.importorskip("dingtalk_stream")

    adapter = _adapter()
    client = dingtalk_stream.DingTalkStreamClient(dingtalk_stream.Credential("id", "secret"))
    client.open_connection = lambda: {"endpoint": "wss://example.invalid", "ticket": "t"}
    adapter._stream_client = client

    def shimmed_connect(*args, **kwargs):
        async def _dial():
            raise AssertionError("must not be awaited in this test")

        return _dial()

    real_sleep = asyncio.sleep

    async def fast_sleep(secs, *a, **k):
        await real_sleep(0)

    with caplog.at_level(logging.INFO), \
            patch.object(dingtalk_stream.stream.websockets, "connect", shimmed_connect), \
            patch("dingtalk_plugin.adapter._installed_websockets_major", return_value=15), \
            patch("asyncio.sleep", new=fast_sleep):
        try:
            await asyncio.wait_for(adapter._run_stream(), timeout=2.0)
        except TimeoutError:
            pass
    assert getattr(adapter, "_fatal_error_code", None) is None
    assert getattr(adapter, "_fatal_error_retryable", None) is None
    warnings = [r for r in caplog.records if "replaced websockets.connect" in r.getMessage()]
    assert len(warnings) == 1, [r.getMessage() for r in warnings]
    sdk = [r for r in caplog.records if r.name == "dingtalk_stream.client"]
    assert len(sdk) <= 5, len(sdk)  # the SDK's own retry loop stays bounded/collapsed
