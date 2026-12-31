"""What a send reports back, and how a reply reaches the chat."""

import contextlib
import json

import pytest

import simplex_plugin.adapter as _simplex

from fake_daemon import FakeDaemon, composed_text, wait_for
from gateway.config import PlatformConfig
from simplex_plugin.adapter import SimplexAdapter, _standalone_send


@contextlib.asynccontextmanager
async def connected(daemon, **extra):
    adapter = SimplexAdapter(PlatformConfig(enabled=True, extra={"ws_url": daemon.url, **extra}))
    assert await adapter.connect()
    try:
        yield adapter
    finally:
        await adapter.disconnect()


def texts(daemon):
    return [composed_text(cmd) for cmd in daemon.commands if cmd.startswith("/_send ")]


def test_replies_are_not_streamed_into_a_chat_that_cannot_edit():
    assert SimplexAdapter.SUPPORTS_MESSAGE_EDITING is False  # what core asks before it streams a reply


@pytest.mark.asyncio
async def test_a_refused_text_of_a_long_reply_can_be_sent_later_without_repeating_the_others(monkeypatch):
    """Core sends the rest of a split reply by asking ``send_chunks``'s callback for the failed text again."""
    asked, refused = [], []

    async def send_chunks(parts, deliver):
        for part in parts:
            asked.append((await deliver(part)).success)
            if not asked[-1]:
                asked.append((await deliver(part)).success)
    monkeypatch.setattr(_simplex, "send_chunks", send_chunks)

    def busy_once(cmd):
        if "(2/3)" in cmd and not refused:
            refused.append(cmd)
            return {"type": "chatCmdError", "chatError": {"type": "errorStore", "storeError": {"type": "dbBusyError"}}}
        return daemon.accept(cmd)

    async with FakeDaemon(reply=busy_once) as daemon, connected(daemon) as adapter:
        await adapter.send("4", "word " * 4000)
        assert asked == [True, False, True, True]
        assert [text[-5:] for text in texts(daemon)] == ["(1/3)", "(2/3)", "(3/3)", "(2/3)"]


@pytest.mark.plugin_registry
def test_tool_steps_do_not_each_become_a_message():
    from gateway.display_config import resolve_display_setting

    assert resolve_display_setting({}, "simplex", "tool_progress") == "off"
    assert resolve_display_setting({"display": {"platforms": {"simplex": {"tool_progress": "all"}}}},
                                   "simplex", "tool_progress") == "all"


@pytest.mark.asyncio
async def test_a_lost_or_refused_message_is_not_reported_as_sent():
    def refuse(cmd):
        error = {"type": "errorStore", "storeError": {"type": "contactNotFound", "contactId": 5}}
        return {"type": "chatCmdError", "chatError": error} if cmd.startswith("/_send @5 ") else None

    async with FakeDaemon(reply=refuse) as daemon, connected(daemon) as adapter:
        refused = await adapter.send("5", "hello")
        assert not refused.success and "contactNotFound" in refused.error
        await adapter._ws.close()
        adapter._ws = None
        lost = await adapter.send("4", "hello")
        assert not lost.success and lost.retryable


@pytest.mark.asyncio
async def test_a_sent_message_carries_the_daemons_item_id():
    async with FakeDaemon() as daemon, connected(daemon) as adapter:
        assert (await adapter.send("4", "one")).message_id == "101"
        assert (await adapter.send("4", "two")).message_id == "102"


def message(text, contact_id=4, **item):
    return {"type": "newChatItems", "chatItems": [{
        "chatInfo": {"type": "direct", "contact": {"contactId": contact_id, "localDisplayName": "someone"}},
        "chatItem": {"chatDir": {"type": "directRcv"}, "meta": {"itemTs": "2026-01-01T00:00:00Z"},
                     "content": {"type": "rcvMsgContent", "msgContent": {"type": "text", "text": text}}, **item}}]}


@pytest.mark.asyncio
async def test_answering_a_file_sent_during_a_turn_does_not_stall_reading(tmp_path):
    """A photo reaches the gateway on the socket reader, which then sends the "still busy" notice itself. Only that
    reader can receive the daemon's reply to the notice."""
    photo = tmp_path / "photo.jpg"
    photo.write_bytes(b"\xff\xd8\xff\xd9")
    seen = []

    async with FakeDaemon() as daemon, connected(daemon) as adapter:
        async def busy(event):
            seen.append(event)
            assert (await adapter.send("4", "still busy")).success
        adapter.handle_message = busy
        for file_id in (1, 2):
            await daemon.emit(message("look", file={"fileId": file_id, "fileName": "photo.jpg",
                                                    "fileSource": {"filePath": str(photo)}}))
        await wait_for(lambda: len(seen) == 2, timeout=5)
        assert texts(daemon) == ["still busy", "still busy"]


@pytest.mark.asyncio
async def test_a_failed_file_does_not_send_the_text_again(tmp_path):
    (tmp_path / "report.pdf").write_text("x")

    def refuse_files(cmd):
        if "filePath" in cmd:
            return {"type": "chatCmdError", "chatError": {"type": "error", "errorType": {"type": "fileNotFound"}}}
        return daemon.accept(cmd)

    async with FakeDaemon(reply=refuse_files) as daemon, connected(daemon) as adapter:
        result = await adapter._send_with_retry("4", f"here it is MEDIA:{tmp_path}/report.pdf")
        assert not result.success and "fileNotFound" in result.error
        assert [text for text in texts(daemon) if text] == ["here it is"]


@pytest.mark.asyncio
@pytest.mark.parametrize("letter", ["a", "語", "\x1b"], ids=["ascii", "three-bytes", "escaped"])
async def test_a_long_message_arrives_whole_in_parts_the_protocol_takes(letter):
    long = "\n".join(letter * 99 for _ in range(150))

    async with FakeDaemon() as daemon:
        async with connected(daemon) as adapter:
            assert adapter.splits_long_messages  # cron does not cut the output first
            assert (await adapter.send("4", long)).success
        live = texts(daemon)
        daemon.commands.clear()
        assert (await _standalone_send(PlatformConfig(enabled=True, extra={"ws_url": daemon.url}), "4", long))["success"]
        for parts in (live, texts(daemon)):
            assert len(parts) > 1 and all(len(json.dumps(p, ensure_ascii=False).encode()) <= 8002 for p in parts)
            assert "".join(parts).count(letter) == long.count(letter)


@pytest.mark.asyncio
@pytest.mark.parametrize("answer, state", [
    ({"type": "chatCmdError", "chatError": {"type": "errorStore", "storeError": {"type": "contactNotFound"}}}, "none"),
    (None, "uncertain"),
], ids=["refused", "unanswered"])
async def test_hermes_send_reports_what_the_daemon_said(monkeypatch, answer, state):
    from gateway.platforms._shared import delivery_state

    monkeypatch.setattr(_simplex, "_SEND_REPLY_SECONDS", 0.2, raising=False)
    async with FakeDaemon(reply=lambda cmd: answer) as daemon:
        result = await _standalone_send(PlatformConfig(enabled=True, extra={"ws_url": daemon.url}), "4", "hello")
    assert "error" in result and delivery_state(result) == state
    assert bool(result.get("permanent")) == (state == "none")
