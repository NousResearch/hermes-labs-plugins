"""Failures the daemon reports after it accepted a message."""

import logging

import pytest

from gateway.config import PlatformConfig
from simplex_plugin.adapter import SimplexAdapter


def update(*statuses):
    return {"type": "chatItemsStatusesUpdated", "chatItems": [{
        "chatInfo": {"type": "direct", "contact": {"contactId": 987654, "localDisplayName": "Alice"}},
        "chatItem": {"chatDir": {"type": "directSnd"}, "meta": {"itemId": 71, "itemStatus": status}}}
        for status in statuses]}


@pytest.fixture
def adapter():
    return SimplexAdapter(PlatformConfig(enabled=True, extra={"ws_url": "ws://127.0.0.1:1"}))


@pytest.mark.asyncio
@pytest.mark.parametrize("status, level, reason", [
    ({"type": "sndErrorAuth"}, logging.WARNING, "auth"),
    ({"type": "sndError", "agentError": {"type": "quota"}}, logging.WARNING, "quota"),
    ({"type": "sndError", "agentError": {"type": "other", "sndError": "secret.example"}}, logging.WARNING, "other"),
    ({"type": "sndWarning", "agentError": {"type": "expired"}}, logging.INFO, "expired"),
    ({"type": "sndError"}, logging.WARNING, "unknown"),
])
async def test_a_late_failure_is_logged_without_naming_the_contact(adapter, caplog, status, level, reason):
    caplog.set_level(logging.INFO)
    await adapter._handle_event({"resp": update(status)})
    [record] = [r for r in caplog.records if "not delivered" in r.getMessage()]
    text = record.getMessage()
    assert record.levelno == level and "71" in text and text.endswith(f"({reason})")
    assert not any(private in text for private in ("Alice", "987654", "secret.example"))


@pytest.mark.asyncio
async def test_progress_and_malformed_updates_are_not_failures(adapter, caplog):
    caplog.set_level(logging.INFO)
    await adapter._handle_event({"resp": update({"type": "sndSent"}, {"type": "sndRcvd"}, None, "x")})
    await adapter._handle_event({"resp": {"type": "chatItemsStatusesUpdated", "chatItems": [None, {}]}})
    assert not [r for r in caplog.records if "not delivered" in r.getMessage() or r.levelno >= logging.ERROR]
