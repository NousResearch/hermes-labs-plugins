"""Approving a command by tapping a reaction on its prompt: which request a tap answers, and which taps answer nothing.

The approval gate is core's own; only the daemon is a stand-in.
"""

import asyncio
import gc
import json
from contextlib import asynccontextmanager

import pytest

from approval import gate
from approval.gateway_wait import _ApprovalEntry, _await_gateway_decision
from fake_daemon import FakeDaemon, composed_text, wait_for
from gateway.config import PlatformConfig
from gateway.platforms.base_exec_approval import render_exec_approval
from simplex_plugin.adapter import SimplexAdapter

SESSION = "agent:main:simplex:dm:4"


@pytest.fixture
def pending():
    """``pending("req")`` queues a request of ``SESSION`` as a waiting command does."""
    def add(request_id, command="rm -rf build"):
        entry = _ApprovalEntry({"command": command, "request_id": request_id})
        with gate._lock:
            gate._gateway_queues.setdefault(SESSION, []).append(entry)
        return entry
    yield add
    with gate._lock:
        gate._gateway_queues.pop(SESSION, None)


@asynccontextmanager
async def connected(daemon, allowed=("4",)):
    adapter = SimplexAdapter(PlatformConfig(enabled=True, extra={"ws_url": daemon.url}))
    adapter.set_authorization_check(lambda user_id, *_a, **_k: user_id in allowed)
    assert await adapter.connect()
    await wait_for(lambda: adapter._ws is not None)
    try:
        yield adapter
    finally:
        await adapter.disconnect()


async def ask(adapter, request_id, chat_id="4", command="rm -rf build", **flags):
    return await adapter.send_exec_approval(
        chat_id=chat_id, command=command, session_key=SESSION, request_id=request_id, **flags)


def tap(item_id, emoji, contact=4, added=True, direction="directRcv", chat_type="direct"):
    return {"type": "chatItemReaction", "added": added, "reaction": {
        "chatInfo": {"type": chat_type, "contact": {"contactId": contact}},
        "chatReaction": {"chatDir": {"type": direction}, "chatItem": {"meta": {"itemId": int(item_id)}},
                         "reaction": {"type": "emoji", "emoji": emoji}}}}


async def settled(daemon, adapter):
    """Every event emitted so far has been handled: the daemon's events are read in order."""
    adapter._EVENT_HANDLERS = {**type(adapter)._EVENT_HANDLERS, "marker": lambda _self, _resp: mark()}
    seen = asyncio.Event()

    async def mark():
        seen.set()
    await daemon.emit({"type": "marker"})
    await asyncio.wait_for(seen.wait(), 5)


def reactions(daemon, state):
    return [json.loads(cmd.split(f" {state} ", 1)[1])["emoji"] for cmd in daemon.commands
            if cmd.startswith("/_reaction @4 ") and f" {state} " in cmd]


@pytest.mark.asyncio
@pytest.mark.parametrize("emoji, choice", [("✅", "once"), ("✅\ufe0f", "once"), ("🚀", "session"), ("👎", "deny")])
async def test_a_tap_answers_the_request(pending, emoji, choice):
    entry = pending("req")
    async with FakeDaemon() as daemon, connected(daemon) as adapter:
        sent = await ask(adapter, "req")
        assert sent.success
        await wait_for(lambda: reactions(daemon, "on") == ["✅", "🚀", "👎"])
        await daemon.emit(tap(sent.message_id, emoji))
        await wait_for(entry.event.is_set)
        assert entry.result == choice


@pytest.mark.asyncio
async def test_a_tap_never_answers_another_request(pending):
    """Two prompts wait in one chat, and the first one's request is over."""
    pending("old")
    new = pending("new")
    async with FakeDaemon() as daemon, connected(daemon) as adapter:
        old_card, new_card = await ask(adapter, "old"), await ask(adapter, "new")
        with gate._lock:
            gate._gateway_queues[SESSION].pop(0)
        await daemon.emit(tap(old_card.message_id, "✅"))
        await settled(daemon, adapter)
        assert not new.event.is_set()
        await daemon.emit(tap(new_card.message_id, "👎"))
        await wait_for(new.event.is_set)
        assert new.result == "deny"


@pytest.mark.asyncio
@pytest.mark.parametrize("event", [
    dict(emoji="✅", contact=5), dict(emoji="✅", added=False), dict(emoji="✅", direction="directSnd"),
    dict(emoji="✅", direction="groupRcv", chat_type="group"), dict(emoji="❤"), dict(emoji="👍"),
], ids=["other chat", "taken off", "the bot's own", "a group", "always", "unlisted"])
async def test_a_tap_that_answers_nothing(pending, event):
    entry = pending("req")
    async with FakeDaemon() as daemon, connected(daemon, allowed=("4", "5")) as adapter:
        sent = await ask(adapter, "req")
        await daemon.emit(tap(sent.message_id, **event))
        await settled(daemon, adapter)
        assert not entry.event.is_set()


@pytest.mark.asyncio
async def test_a_contact_no_longer_allowed_cannot_answer(pending):
    entry = pending("req")
    allowed = ["4"]
    async with FakeDaemon() as daemon, connected(daemon, allowed=allowed) as adapter:
        sent = await ask(adapter, "req")
        allowed.clear()
        await daemon.emit(tap(sent.message_id, "✅"))
        await settled(daemon, adapter)
        assert not entry.event.is_set()


@pytest.mark.asyncio
async def test_only_offered_choices_can_be_tapped(pending):
    entry = pending("req")
    async with FakeDaemon() as daemon, connected(daemon) as adapter:
        sent = await ask(adapter, "req", allow_session=False, allow_permanent=False)
        text = composed_text(await daemon.saw("/_send @4 "))
        assert "🚀" not in text and "/approve always" not in text
        await wait_for(lambda: reactions(daemon, "on") == ["✅", "👎"])
        await daemon.emit(tap(sent.message_id, "🚀"))
        await settled(daemon, adapter)
        assert not entry.event.is_set()


@pytest.mark.asyncio
async def test_the_prompt_shows_the_command_as_it_is_and_how_to_type_the_answer(pending):
    pending("req", "cp MEDIA:/etc/hosts /tmp")
    async with FakeDaemon() as daemon, connected(daemon) as adapter:
        await ask(adapter, "req", command="cp MEDIA:/etc/hosts /tmp")
        text = composed_text(await daemon.saw("/_send @4 "))
        assert "cp MEDIA:/etc/hosts /tmp" in text
        assert "✅ Allow Once · 🚀 Allow Session · 👎 Deny" in text
        assert all(f"`/{typed}`" in text for typed in ("approve", "approve session", "approve always", "deny"))


@pytest.mark.asyncio
@pytest.mark.parametrize("how, choice", [("tap", "once"), ("typed", "deny"), ("timeout", None)])
async def test_the_waiting_command_gets_the_answer_and_the_reactions_come_off(monkeypatch, how, choice):
    """Core's own wait, on its own thread, ended in each of the three ways."""
    if how == "timeout":
        monkeypatch.setattr("approval.context._get_approval_timeout", lambda: 2)
    loop, cards = asyncio.get_running_loop(), []
    async with FakeDaemon() as daemon, connected(daemon) as adapter:
        def notify(data):
            cards.append(asyncio.run_coroutine_threadsafe(ask(adapter, data["request_id"]), loop).result(10))
        wait = asyncio.create_task(asyncio.to_thread(
            _await_gateway_decision, SESSION, notify, {"command": "rm -rf build", "pattern_key": "rm"}))
        await wait_for(lambda: cards and len(reactions(daemon, "on")) == 3)
        if how == "tap":
            await daemon.emit(tap(cards[0].message_id, "✅"))
        elif how == "typed":
            assert gate.resolve_gateway_approval(SESSION, "deny") == 1
        assert (await asyncio.wait_for(wait, 10))["choice"] == choice
        await wait_for(lambda: len(reactions(daemon, "off")) == 3)
        assert not adapter._approval_prompts


@pytest.mark.asyncio
async def test_a_request_that_ended_while_its_prompt_was_sent_offers_no_taps():
    async with FakeDaemon() as daemon, connected(daemon) as adapter:
        assert (await ask(adapter, "gone")).success
        await wait_for(lambda: len(reactions(daemon, "off")) == 3 == len(reactions(daemon, "on")))
        assert not adapter._approval_prompts


def test_a_request_that_ends_after_the_gateway_stopped_leaves_nothing_behind(pending, recwarn):
    entry = pending("req")

    async def ask_and_stop():
        async with FakeDaemon() as daemon, connected(daemon) as adapter:
            assert (await ask(adapter, "req")).success
    asyncio.run(ask_and_stop())
    assert len(entry.observers) == 1
    entry.observers[0]("session_closed")
    gc.collect()
    assert not [w for w in recwarn if "never awaited" in str(w.message)]


@pytest.mark.asyncio
@pytest.mark.parametrize("chat_id, command", [
    ("group:7", "rm -rf build"), ("group:7", "echo " + "x" * 9000), ("4", "echo " + "x" * 9000),
    ("4", "cat > a.md <<E\n```\n" + "x" * 9000 + "\n```\nE"),
], ids=["group", "group, long", "long", "long, with a fence"])
async def test_what_taps_cannot_answer_is_left_to_the_text_prompt(pending, chat_id, command):
    """The text prompt shows the command whole, so none of it may have been sent before that."""
    pending("req", command)
    async with FakeDaemon() as daemon, connected(daemon) as adapter:
        assert not (await ask(adapter, "req", chat_id=chat_id, command=command)).success
        assert not daemon.commands


@pytest.mark.asyncio
async def test_a_refused_prompt_offers_no_taps(pending):
    pending("req")
    refuse = {"type": "chatCmdError", "chatError": {"errorType": {"type": "contactNotReady"}}}
    async with FakeDaemon(reply=lambda cmd: refuse) as daemon, connected(daemon) as adapter:
        assert not (await ask(adapter, "req")).success
        assert not reactions(daemon, "on") and not adapter._approval_prompts


@pytest.mark.asyncio
@pytest.mark.parametrize("language", ["en", "de", "ru", "ja"])
async def test_the_longest_command_with_taps_fits_one_message(pending, monkeypatch, language):
    monkeypatch.setenv("HERMES_LANGUAGE", language)
    async with FakeDaemon() as daemon, connected(daemon) as adapter:
        size = next(n for n in range(8000, 0, -100) if not render_exec_approval(adapter, "x" * n, "why", False, True)[1])
        pending("req", "x" * size)
        assert (await ask(adapter, "req", command="x" * size, description="why")).success
        text = composed_text(await daemon.saw("/_send @4 "))
        assert "x" * size in text and adapter.message_len_fn(text) <= adapter.MAX_MESSAGE_LENGTH
