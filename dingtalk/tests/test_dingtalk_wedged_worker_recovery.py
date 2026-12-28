"""Regression tests for replacing a wedged DingTalk open_connection worker (#184)."""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import dingtalk.adapter as mod


def test_wedged_worker_replaced_after_max_age_and_late_completion_isolated(monkeypatch):
    monkeypatch.setattr(mod, "_OPEN_CONNECTION_WAIT_S", 0.02)
    monkeypatch.setattr(mod, "_OPEN_CONNECTION_MAX_WORKER_AGE_S", 0.05)

    release_first = threading.Event()
    calls = 0

    def fake_open_connection():
        nonlocal calls
        calls += 1
        if calls == 1:
            release_first.wait(timeout=2.0)
            return "STALE"
        return "FRESH"

    client = SimpleNamespace(open_connection=fake_open_connection)
    mod._offload_open_connection(client)

    assert client.open_connection() is None
    assert calls == 1

    time.sleep(0.08)
    assert client.open_connection() is None
    assert calls == 1  # expired worker abandoned on this call

    assert client.open_connection() == "FRESH"
    assert calls == 2

    release_first.set()
    time.sleep(0.05)
    assert client.open_connection() == "FRESH"
