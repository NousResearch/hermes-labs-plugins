"""The live adapter tells the truth: unsent lines are failures, refused joins are named, every channel kind is a
channel."""

import importlib
import logging

import pytest

from gateway.config import PlatformConfig

irc = importlib.import_module("irc_plugin.adapter")


class Writer:
    """A connection that closes after ``lives`` lines."""

    def __init__(self, lives=99):
        self.lives, self.lines = lives, []

    def is_closing(self):
        return len(self.lines) >= self.lives

    def write(self, data):
        self.lines.append(data.decode().rstrip("\r\n"))

    async def drain(self):
        return None


@pytest.fixture
def adapter(monkeypatch):
    async def no_wait(_seconds):
        return None

    monkeypatch.setattr(irc.asyncio, "sleep", no_wait)
    made = irc.IRCAdapter(PlatformConfig(enabled=True, extra={
        "server": "irc.example", "nickname": "hermes", "channel": "#one,#two"}))
    made._registered = True
    return made


@pytest.mark.asyncio
async def test_a_reply_cut_by_a_lost_connection_is_not_reported_as_sent(adapter):
    adapter._writer = Writer(lives=1)
    result = await adapter.send("#one", "first\nsecond\nthird")
    assert result.success is False and adapter._writer.lines == ["PRIVMSG #one :first"]
    assert adapter._is_partial_delivery(result)  # so nobody sends "first" again


@pytest.mark.asyncio
@pytest.mark.parametrize("channel", ["#one", "&local", "+modeless", "!ABCDEsafe"])
async def test_every_channel_kind_needs_the_nick_and_gets_the_reply(adapter, monkeypatch, channel):
    seen = []

    async def capture(**kwargs):
        seen.append((kwargs["chat_id"], kwargs["chat_type"], kwargs["text"]))

    monkeypatch.setattr(adapter, "_dispatch_message", capture)
    await adapter._handle_line(f":ann!u@h PRIVMSG {channel} :just chatting")
    assert seen == []
    await adapter._handle_line(f":ann!u@h PRIVMSG {channel} :hermes: hello")
    assert seen == [(channel, "group", "hello")]
    assert (await adapter.get_chat_info(channel))["type"] == "group"


@pytest.mark.asyncio
async def test_a_refused_join_is_named_in_the_log(adapter, caplog):
    with caplog.at_level(logging.ERROR):
        await adapter._handle_line(":srv 473 hermes #two :Cannot join channel (+i)")
        await adapter._handle_line(":srv 403 hermes #elsewhere :No such channel")  # an answer to something else
    assert [r.getMessage() for r in caplog.records] == ["IRC: could not join #two: Cannot join channel (+i) (473)"]
    assert not adapter.has_fatal_error


def test_replies_are_not_streamed_as_edits(adapter):
    assert adapter.SUPPORTS_MESSAGE_EDITING is False
