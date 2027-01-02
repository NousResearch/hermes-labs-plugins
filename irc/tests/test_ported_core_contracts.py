"""Contracts hermes-agent's shared suites pinned for the bundled IRC adapter, ported with it."""

import asyncio
import os

import pytest

import agent.redact as _redact
import agent.secret_scope as ss
from gateway.config import GatewayConfig, PlatformConfig
from irc_plugin import adapter as irc
from irc_plugin._i18n import _MESSAGES, t

_FAKE_TOKEN = "hermes-test-bearer-credential-ABCDEFGHIJKLMNOPQRSTUVWX"


@pytest.mark.parametrize("wrapped,payload", [
    ("`__init__.py` and `*args, **kwargs`", "__init__.py and *args, **kwargs"),
    ("```python\n# comment\ndef __init__(self, *args, **kw):\n```", "# comment\ndef __init__(self, *args, **kw):"),
    ("2 * 3 * 4 = 24, 5*3*2 and x**2 + y**2", "2 * 3 * 4 = 24, 5*3*2 and x**2 + y**2"),
    ("***both***, *a*, GPT**模型**", "both, a, GPT模型"),
    ("[[Fix] Harden tokens](https://e.com/1)", "[Fix] Harden tokens (https://e.com/1)"),
    ("[\\[16\\]](https://e.com/1)", "[16] (https://e.com/1)"),
])
def test_only_real_markdown_is_removed(wrapped, payload):
    assert irc.IRCAdapter._strip_markdown(f"**Run:**\n{wrapped}\n**Done.**") == f"Run:\n{payload}\nDone."


_DOC = "https://docs.python.org/3/reference/datamodel.html#object."


@pytest.mark.parametrize("text,sent", [
    ("See https://e.com/src/__init__.py, ok", "See https://e.com/src/__init__.py, ok"),
    ("https://e.com/_next_/a.js?v=_1_&x=1", "https://e.com/_next_/a.js?v=_1_&x=1"),
    ("https://e.com/_a then https://e.com/b_c_ ok", "https://e.com/_a then https://e.com/b_c_ ok"),
    (f"{_DOC}__init__ and {_DOC}__repr__", f"{_DOC}__init__ and {_DOC}__repr__"),
    ("[src](https://e.com/__init__.py)", "src (https://e.com/__init__.py)"),
    ("![alt](https://e.com/_a_/b.png)", "https://e.com/_a_/b.png"),
    # The Markdown around an address is still removed.
    ("**https://e.com/__init__.py** and __Docs: https://e.com/a_b__", "https://e.com/__init__.py and Docs: https://e.com/a_b"),
    ("_see https://e.com/_x_/y_, *or https://e.com/z*", "see https://e.com/_x_/y, or https://e.com/z"),
])
def test_a_link_arrives_as_written(text, sent):
    """Through the live send path: what the channel reads, not only what the helper returns."""
    adapter = irc.IRCAdapter(PlatformConfig(enabled=True, extra={"server": "irc.example", "channel": "#x"}))
    assert adapter._split_message(text, "#x") == [sent]


@pytest.mark.asyncio
async def test_standalone_failure_is_redacted(monkeypatch):
    monkeypatch.setattr(_redact, "_REDACT_ENABLED", True)  # snapshotted at import; never inherit the shell's

    async def _boom(*a, **k):
        raise OSError(f"refused; proxy Authorization: Basic {_FAKE_TOKEN}")

    monkeypatch.setattr(irc.asyncio, "open_connection", _boom)
    result = await irc._standalone_send(
        PlatformConfig(enabled=True, extra={"server": "irc.example", "channel": "#x", "nickname": "h"}), "#x", "hi")
    assert "refused" in result["error"] and _FAKE_TOKEN not in result["error"]


def test_env_enablement_reads_only_the_profiles_own_scope(monkeypatch):
    for name, value in {"IRC_SERVER": "default.example", "IRC_CHANNEL": "#default", "IRC_PORT": "6667"}.items():
        monkeypatch.setenv(name, value)
    ss.set_multiplex_active(True)
    token = ss.set_secret_scope({"IRC_SERVER": "own.example", "IRC_CHANNEL": "#own"})
    try:
        seed = irc._env_enablement()
    finally:
        ss.reset_secret_scope(token)
        ss.set_multiplex_active(False)
    assert (seed["server"], seed["channel"], seed["home_channel"]["chat_id"]) == ("own.example", "#own", "#own")
    assert "port" not in seed


def test_declining_reconfigure_writes_nothing(monkeypatch):
    """The wizard goes through the shared "Reconfigure?" gate and leaves a configured profile alone."""
    import hermes_cli.setup as setup_mod

    home_env = os.path.join(os.environ["HERMES_HOME"], ".env")
    monkeypatch.setenv("IRC_SERVER", "irc.example")
    monkeypatch.setattr(setup_mod, "prompt_yes_no", lambda *a, **k: False)
    monkeypatch.setattr("hermes_cli.cli_output.prompt", lambda *a, **k: pytest.fail("asked past the gate"))
    irc.interactive_setup()
    assert not os.path.exists(home_env)


@pytest.mark.parametrize("language,expected", [("de", "de"), ("zh-TW", "zh-hant"), ("pt-BR", "pt"), ("xx", "en")])
def test_quit_reasons_follow_the_profiles_language(monkeypatch, language, expected):
    monkeypatch.setenv("HERMES_LANGUAGE", language)
    assert t("quit_message") == _MESSAGES[expected]["quit_message"]


def test_quit_reason_follows_display_language():
    with open(os.path.join(os.environ["HERMES_HOME"], "config.yaml"), "w", encoding="utf-8") as stream:
        stream.write("display:\n  language: fr\n")
    assert t("standalone_quit") == _MESSAGES["fr"]["standalone_quit"]


@pytest.mark.asyncio
async def test_split_text_merges_through_the_receive_loop(monkeypatch):
    """The read loop awaits ``handle_message`` per line, so two quick lines to a busy bot must still arrive as one."""
    from gateway.platforms.base import SendResult
    from gateway.platforms.event import MessageEvent
    from gateway.run import GatewayRunner
    from gateway.session_authority import initialize_session_authority
    from gateway.session_ingress_burst import holds_busy_burst
    from gateway.session_results import execution_result

    monkeypatch.setenv("IRC_ALLOWED_USERS", "sender")
    adapter = irc.IRCAdapter(PlatformConfig(enabled=True, typing_indicator=False, extra={
        "server": "irc.example.invalid", "nickname": "testbot", "allowed_users": ["sender"]}))
    source = adapter.build_source(chat_id="sender", chat_name="sender", chat_type="dm",
                                  user_id="sender", user_name="sender")
    runner = GatewayRunner(GatewayConfig())

    async def send(chat_id, content, reply_to=None, metadata=None):
        return SendResult(success=True, message_id="sent")

    monkeypatch.setattr(adapter, "send", send)
    adapter.gateway_runner = runner
    runner.adapters = {adapter.platform: adapter}
    await initialize_session_authority(runner, profile_id="default", instance_id="owner")
    runner._wire_adapter_handlers(adapter, busy_text_mode="queue")
    running, finish, executed = asyncio.Event(), asyncio.Event(), []

    async def turn(event, source, quick_key, run_generation):
        executed.append(event.text)
        if event.text == "A":
            running.set()
            await finish.wait()
        execution_result.get()["result"] = {"final_response": "ok", "messages": []}
        return "ok"

    monkeypatch.setattr(runner, "_handle_message_with_agent", turn)
    await adapter.handle_message(MessageEvent(text="A", source=source, message_id="A"))
    await asyncio.wait_for(running.wait(), 10)
    adapter._reader = asyncio.StreamReader()
    adapter._reader.feed_data(b":sender!u@h PRIVMSG testbot :first half\r\n"
                              b":sender!u@h PRIVMSG testbot :second half\r\n")
    adapter._reader.feed_eof()
    await asyncio.wait_for(adapter._receive_loop(), 10)
    finish.set()
    key = adapter._event_session_key(MessageEvent(text="", source=source))
    async with asyncio.timeout(15):
        while holds_busy_burst(adapter, key) or len(executed) < 2:
            await asyncio.sleep(0.05)
    await asyncio.sleep(0.2)
    await asyncio.to_thread(runner.session_store.close_all_db_handles)
    assert executed == ["A", "first half\nsecond half"]
