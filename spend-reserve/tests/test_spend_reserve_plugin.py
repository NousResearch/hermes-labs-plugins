"""spend-reserve, loaded through real plugin discovery and driven through core's real
``llm_execution`` middleware chain, ``subagent_start`` hook and auxiliary relay hooks. A counting
fake provider stands in for the network."""

import contextvars
import os
import subprocess
import sys
import textwrap
import threading
from pathlib import Path
from types import SimpleNamespace

import httpx
import openai
import pytest

PLUGIN_DIR = Path(__file__).resolve().parents[1]
REQUEST = {"model": "test-model", "messages": [{"role": "user", "content": "hi"}], "max_tokens": 1000}


class Provider:
    """Counts calls that reached it; optionally fails them."""

    def __init__(self, fail=None):
        self.calls, self.fail, self.lock = 0, fail, threading.Lock()

    def __call__(self, request=None):
        with self.lock:
            self.calls += 1
        if self.fail:
            raise self.fail
        usage = SimpleNamespace(prompt_tokens=0, completion_tokens=1000)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))], usage=usage)


def call(provider, session_id="chat", api_mode="chat_completions"):
    from hermes_cli.middleware import run_llm_execution_middleware

    response = run_llm_execution_middleware(dict(REQUEST), provider, session_id=session_id, model="test-model",
                                            provider="custom", api_mode=api_mode)
    return "ran" if response is not None and getattr(response, "id", "").find("spend") < 0 else "held"


def _rows():
    import sqlite3

    conn = sqlite3.connect(Path(os.environ["HERMES_HOME"]) / "plugin-data" / "spend-reserve" / "ledger.db")
    try:
        return conn.execute("SELECT kind, tree, state, reason, round(amount, 4), basis FROM entries "
                            "ORDER BY created").fetchall()
    finally:
        conn.close()


@pytest.mark.parametrize("plugin", [{"daily_usd": 0.0}], indirect=True)
@pytest.mark.parametrize("api_mode", ["chat_completions", "anthropic_messages", "codex_responses", "bedrock_converse"])
def test_a_held_call_is_a_finished_reply_on_every_transport(plugin, api_mode):
    """The held reply passes the session transport's own validation and normalizes to a final
    assistant message with the reason and no tool calls, so the turn ends without a retry."""
    from agent.transports import get_transport
    from hermes_cli.middleware import run_llm_execution_middleware

    provider = Provider()
    response = run_llm_execution_middleware(dict(REQUEST), provider, session_id="chat", model="test-model",
                                            provider="custom", api_mode=api_mode)
    transport = get_transport(api_mode)
    assert transport.validate_response(response)
    normalized = transport.normalize_response(response)
    assert normalized.content.startswith("Held by spend-reserve: today's allowance is used up.")
    assert not normalized.tool_calls and normalized.finish_reason == "stop"
    assert provider.calls == 0


@pytest.mark.parametrize("plugin", [{"per_task_usd": 0.5}], indirect=True)
def test_one_run_shares_one_limit_across_racing_subagents_retries_and_stops(plugin):
    from hermes_cli.plugins import invoke_hook

    provider = Provider()
    # Per-run limit $0.50 = 5 calls. The parent spends 4; two subagents race for the last one.
    assert [call(provider, "parent") for _ in range(4)] == ["ran"] * 4
    for child in ("child-1", "child-2"):  # what delegate_task fires when it builds each child
        invoke_hook("subagent_start", parent_session_id="parent", child_session_id=child)
    invoke_hook("subagent_start", parent_session_id="child-1", child_session_id="grandchild")
    barrier, outcomes = threading.Barrier(2), []

    def child(name):
        barrier.wait()
        outcomes.append(call(provider, name))

    workers = [threading.Thread(target=contextvars.copy_context().run, args=(child, name))
               for name in ("child-1", "grandchild")]
    for w in workers:
        w.start()
    for w in workers:
        w.join()
    assert sorted(outcomes) == ["held", "ran"] and provider.calls == 5
    # A retry is a new call against the same run: it cannot reset the limit.
    assert call(provider, "parent") == "held" and provider.calls == 5
    # A call stopped mid-flight gives its booking back; another run is unaffected.
    assert [call(provider, "other") for _ in range(4)] == ["ran"] * 4
    with pytest.raises(KeyboardInterrupt):
        call(Provider(fail=KeyboardInterrupt()), "other")
    assert call(provider, "other") == "ran"
    assert call(provider, "other") == "held"


def _rate_limited():
    """What the OpenAI SDK raises on a bare HTTP 429."""
    response = httpx.Response(429, request=httpx.Request("POST", "https://provider.test/v1/chat/completions"))
    return openai.RateLimitError("Too Many Requests", response=response, body=None)


def _aux(provider, *, model="test-model"):
    from agent.auxiliary_hooks import run_with_aux_hooks

    return run_with_aux_hooks(provider, aux_task="compression", metadata={}, client=None,
                              kwargs={**REQUEST, "model": model}, provider="custom", model=model,
                              api_mode="chat_completions")


@pytest.mark.parametrize("plugin", [{"daily_usd": 1.0, "reserves": {"brief": 0.4}}], indirect=True)
def test_a_reserved_job_and_its_subagents_keep_their_share_while_ad_hoc_work_is_held(plugin):
    from agent.delegation_context import delegated_child_context
    from cron.execution_identity import enter_cron_execution, exit_cron_execution
    from hermes_cli.plugins import invoke_hook

    sr = plugin
    provider = Provider()
    # Allowance $1.00 with $0.40 set aside for "brief": ad hoc work gets $0.60. Five chat calls
    # and one auxiliary call ($0.10, counted after it ran: it cannot be held) use it up.
    outcomes = [call(provider, f"chat-{i}") for i in range(5)]
    _aux(provider)
    outcomes += [call(provider, f"chat-{i}") for i in range(5, 7)]
    assert outcomes == ["ran"] * 5 + ["held"] * 2 and provider.calls == 6

    job = {"id": "j1", "name": "brief", "prompt": "x", "deliver": "local"}
    token = enter_cron_execution(job, "exec-1", {"source": "builtin"})
    try:
        # The provider answers HTTP 429: the booking is released as held by the provider.
        with pytest.raises(openai.RateLimitError):
            call(Provider(fail=_rate_limited()), "cron-session")
        status = sr.render_status(sr.LEDGER.snapshot(sr._policy()), sr._policy())
        assert "brief  reserve $0.40 | used $0.00 | kept $0.40" in status
        assert "provider capacity is not guaranteed" in status
        assert "counted after they ran: spend-reserve cannot hold them" in status
        assert call(provider, "cron-session") == "ran"
        invoke_hook("subagent_start", parent_session_id="cron-session", child_session_id="brief-child")
        # The child runs where cron identity is hidden (a delegated child): lineage finds the run.
        with delegated_child_context("brief-child"):
            assert sr._cron_run() is None
            assert [call(provider, "brief-child") for _ in range(3)] == ["ran"] * 3
            assert call(provider, "brief-child") == "held"
    finally:
        exit_cron_execution(token)
    assert provider.calls == 10
    trees = {tree for kind, tree, state, *_ in _rows() if state == "settled" and kind == "call"}
    assert "cron:exec-1" in trees and "session:brief-child" not in trees


_HOLDER = textwrap.dedent("""
    import importlib.util, sys
    spec = importlib.util.spec_from_file_location("sr_holder", sys.argv[1] + "/__init__.py",
                                                  submodule_search_locations=[sys.argv[1]])
    pkg = importlib.util.module_from_spec(spec); sys.modules["sr_holder"] = pkg; spec.loader.exec_module(pkg)
    import sr_holder.reserve as sr
    policy = sr._ledger.Policy.from_settings({"daily_usd": 0.12, "reserves": {"brief": 0.06},
                                              "prices": {"test-model": {"input": 0, "output": 100}}})
    decision = sr.LEDGER.admit(policy=policy, tree="session:long-stream", job="", model="test-model", estimate=0.06)
    print("granted" if decision.granted else decision.reason, flush=True)
    sys.stdin.read()  # an in-flight call: never settles until this process is killed
""")


@pytest.mark.parametrize("plugin", [{"daily_usd": 0.12, "reserves": {"brief": 0.06}}], indirect=True)
def test_a_running_call_keeps_its_booking_until_its_process_dies(plugin):
    """A long call in another process keeps its booking however much time passes; once that
    process dies without settling, its booking comes back."""
    sr = plugin
    holder = subprocess.Popen([sys.executable, "-c", _HOLDER, str(PLUGIN_DIR)], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True, encoding="utf-8")
    try:
        assert holder.stdout.readline().strip() == "granted"
        later = sr._ledger.Ledger(sr._connect, sr._owners_dir, clock=lambda: __import__("time").time() + 86400)
        policy = sr._policy()
        ad_hoc = later.admit(policy=policy, tree="session:second", job="", model="test-model", estimate=0.06)
        assert (ad_hoc.granted, ad_hoc.reason, round(ad_hoc.in_flight, 2)) == (False, "reserve", 0.06)
        holder.kill()  # no cleanup runs: SIGKILL on POSIX, TerminateProcess on Windows
        holder.wait()
        assert later.admit(policy=policy, tree="session:second", job="", model="test-model", estimate=0.06).granted
    finally:
        if holder.poll() is None:
            holder.kill()
            holder.wait()


@pytest.mark.parametrize("plugin", [
    {"daily_usd": 1.0, "reserves": {"brief": "bad"}},
    {"daily_usd": -1},
    {"daily_usd": "nan"},
    {"per_task_usd": float("inf")},
    {"daily_usd": 1.0, "default_output_tokens": -1000},
    {"daily_usd": 1.0, "allow_unpriced": "maybe"},
    {"daily_usd": 1.0, "allow_unpriced": "false", "prices": {}},  # quoted false is false: unpriced held
], indirect=True)
def test_unusable_settings_hold_the_call_locally(plugin):
    provider = Provider()
    assert call(provider) == "held" and provider.calls == 0


@pytest.mark.parametrize("plugin", [{"daily_usd": 1.0}], indirect=True)
def test_a_ledger_that_cannot_be_reached_holds_the_call_locally(plugin, monkeypatch):
    import sqlite3

    sr = plugin
    sr.LEDGER.snapshot(sr._policy())  # create the file
    monkeypatch.setattr(sr._ledger, "BUSY_TIMEOUT_MS", 200)
    blocker = sqlite3.connect(Path(os.environ["HERMES_HOME"]) / "plugin-data" / "spend-reserve" / "ledger.db")
    blocker.execute("BEGIN IMMEDIATE")
    try:
        provider = Provider()
        assert call(provider) == "held" and provider.calls == 0
    finally:
        blocker.rollback()
        blocker.close()


@pytest.mark.parametrize("plugin", [{"daily_usd": 1.0}], indirect=True)
@pytest.mark.parametrize("bad", [-5000, float("inf"), float("nan"), True])
def test_reported_usage_that_is_not_a_token_count_is_not_trusted(plugin, bad):
    from hermes_cli.middleware import run_llm_execution_middleware

    def provider(_req):
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))],
                               usage=SimpleNamespace(prompt_tokens=0, completion_tokens=bad))

    run_llm_execution_middleware(dict(REQUEST), provider, session_id="chat", model="test-model",
                                 provider="custom", api_mode="chat_completions")
    assert [(state, amount, basis) for _k, _t, state, _r, amount, basis in _rows()] == [("settled", 0.1, "estimate")]


@pytest.mark.parametrize("plugin", [{"daily_usd": 0.2}], indirect=True)
def test_a_call_may_fill_the_limit_exactly_and_nothing_runs_after_it(plugin):
    from hermes_cli.middleware import run_llm_execution_middleware

    provider = Provider()
    assert [call(provider) for _ in range(2)] == ["ran", "ran"]  # $0.10 + $0.10 == $0.20
    # A zero-cost admission (a MoA turn's own request) is held once nothing is left.
    response = run_llm_execution_middleware(dict(REQUEST), provider, session_id="moa", model="preset",
                                            provider="moa", api_mode="chat_completions")
    assert "spend-reserve" in response.id and provider.calls == 2


@pytest.mark.parametrize("plugin", [{"daily_usd": 0.0}], indirect=True)
def test_a_held_top_level_cron_run_declares_failure_and_a_child_does_not(plugin):
    from agent.delegation_context import delegated_child_context
    from agent.transports import get_transport
    from cron.execution_identity import enter_cron_execution, exit_cron_execution
    from cron.scheduler_turn_verdict import _cron_failure_marker_error
    from hermes_cli.middleware import run_llm_execution_middleware

    def held_text(session):
        response = run_llm_execution_middleware(dict(REQUEST), Provider(), session_id=session, model="test-model",
                                                provider="custom", api_mode="chat_completions")
        return get_transport("chat_completions").normalize_response(response).content

    token = enter_cron_execution({"id": "j1", "name": "brief", "prompt": "x", "deliver": "local"},
                                 "exec-1", {"source": "builtin"})
    try:
        top = held_text("cron-session")
        with delegated_child_context("child"):
            child = held_text("child")
    finally:
        exit_cron_execution(token)
    assert top.splitlines()[0] == "[CRON_FAILURE]"
    assert "Held by spend-reserve" in _cron_failure_marker_error(top)
    assert _cron_failure_marker_error(child) is None and child.startswith("Held by spend-reserve")




@pytest.mark.parametrize("plugin", [
    {"__raw__": [{"daily_usd": 0}]},                       # settings is a list, not a mapping
    {"__raw__": "daily_usd: 0"},                           # settings is a string
    {"daily_usd": 1.0, "reserves": False},
    {"daily_usd": 1.0, "prices": False},
    {"daily_usd": 0.0, "default_output_tokens": 10 ** 350},
    {"daily_usd": 1.0, "default_output_tokens": 1.5},
    {"daily_usd": 1.0, "allow_unpriced": True, "prices": {"test-model": {"input": 0, "output": -2}}},
    {"daily_usd": 1.0, "prices": {"test-model": {"input": 0}}},
], indirect=True)
def test_malformed_settings_hold_the_call_before_dispatch(plugin):
    provider = Provider()
    assert call(provider) == "held" and provider.calls == 0


@pytest.mark.parametrize("plugin", [{"daily_usd": 1.0}], indirect=True)
@pytest.mark.parametrize("where", ["_policy", "_identity", "_estimate"])
def test_any_admission_error_holds_the_call_before_dispatch(plugin, monkeypatch, where):
    def boom(*_a, **_k):
        raise OverflowError("int too large to convert to float")

    monkeypatch.setattr(plugin, where, boom)
    provider = Provider()
    assert call(provider) == "held" and provider.calls == 0


@pytest.mark.parametrize("plugin", [{"daily_usd": 1.0}], indirect=True)
def test_a_bookkeeping_error_after_dispatch_never_reruns_the_provider(plugin, monkeypatch):
    def broken(*_a, **_k):
        raise RuntimeError("ledger gone")

    monkeypatch.setattr(plugin.LEDGER, "settle", broken)
    provider = Provider()
    assert call(provider) == "ran" and provider.calls == 1
    monkeypatch.setattr(plugin.LEDGER, "release", broken)
    failing = Provider(fail=_rate_limited())
    with pytest.raises(openai.RateLimitError):
        call(failing)
    assert failing.calls == 1


@pytest.mark.parametrize("plugin", [{"daily_usd": 1.0}], indirect=True)
@pytest.mark.parametrize("usage, expected", [
    ({}, (0.1, "estimate")),
    (SimpleNamespace(), (0.1, "estimate")),
    ({"total_tokens": 1000}, (0.1, "estimate")),
    ({"prompt_tokens": 10}, (0.1, "estimate")),
    ({"completion_tokens": 1000}, (0.1, "estimate")),
    ({"prompt_tokens": 10, "completion_tokens": 2.5}, (0.1, "estimate")),
    ({"prompt_tokens": 0, "completion_tokens": 0}, (0.0, "usage")),
    ({"input_tokens": 0, "output_tokens": 500}, (0.05, "usage")),
])
def test_usage_without_whole_input_and_output_counts_settles_at_the_estimate(plugin, usage, expected):
    from hermes_cli.middleware import run_llm_execution_middleware

    def provider(_req):
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))], usage=usage)

    run_llm_execution_middleware(dict(REQUEST), provider, session_id="chat", model="test-model",
                                 provider="custom", api_mode="chat_completions")
    assert [(amount, basis) for *_x, amount, basis in _rows()] == [expected]


def _load_hosted_package(tmp_path, monkeypatch, isolation):
    import importlib

    home = tmp_path / "hermes-home"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    (home / "config.yaml").write_text(f"plugins:\n  isolation: {isolation}\n  enabled: [spend-reserve]\n",
                                      encoding="utf-8")
    name = f"sr_hosted_{isolation}"
    spec = importlib.util.spec_from_file_location(name, PLUGIN_DIR / "__init__.py",
                                                  submodule_search_locations=[str(PLUGIN_DIR)])
    package = importlib.util.module_from_spec(spec)
    sys.modules[name] = package
    spec.loader.exec_module(package)
    hooks, middleware = {}, []
    run = {"cron": None}
    ctx = SimpleNamespace(register_middleware=lambda *a: middleware.append(a),
                          register_hook=lambda name, cb: hooks.setdefault(name, cb),
                          register_cli_command=lambda *a, **k: None,
                          current_cron_execution=lambda: run["cron"])
    package.register(ctx)
    return hooks, middleware, run


def test_under_host_isolation_only_an_advisory_notice_is_registered(tmp_path, monkeypatch):
    """The host cannot carry the hold or the booking, so nothing is enforced there: the plugin only
    registers a pre_llm_call notice asking Hermes to stop the turn (skippable, fail-open hooks),
    marks a top-level cron run failed, and never changes the isolation setting."""
    hooks, middleware, run = _load_hosted_package(tmp_path, monkeypatch, "host")
    assert middleware == [] and set(hooks) == {"pre_llm_call"}
    verdict = hooks["pre_llm_call"](session_id="s", user_message="hi")
    assert verdict["action"] == "block"
    assert "plugins.isolation: in_process" in verdict["message"]
    assert "not enforced" in verdict["message"] and "advisory" in verdict["message"]
    assert not verdict["message"].startswith("[CRON_FAILURE]")
    run["cron"] = SimpleNamespace(job_name="brief", job_id="j1", execution_id="e1")
    assert hooks["pre_llm_call"](session_id="s")["message"].splitlines()[0] == "[CRON_FAILURE]"
    assert "isolation: host" in (Path(os.environ["HERMES_HOME"]) / "config.yaml").read_text()


def test_in_process_isolation_registers_the_enforcement(tmp_path, monkeypatch):
    hooks, middleware, _run = _load_hosted_package(tmp_path, monkeypatch, "in_process")
    assert [m[0] for m in middleware] == ["llm_execution"]
    assert "pre_llm_call" not in hooks


def test_the_host_notice_uses_only_published_config_not_the_host_env_marker(tmp_path, monkeypatch):
    """With plugins.isolation unset (in_process), Hermes' unpublished host-process env marker alone
    does not switch the plugin to the host notice: detection is public config only."""
    monkeypatch.setenv("HERMES_PLUGIN_HOST_PROCESS", "1")
    hooks, middleware, _run = _load_hosted_package(tmp_path, monkeypatch, "in_process")
    assert [m[0] for m in middleware] == ["llm_execution"] and "pre_llm_call" not in hooks


# --- settings vs the legacy ``config`` subtree: same per-key precedence as ctx.get_config ----------

LEGACY_PRICES = {"test-model": {"input": 0.0, "output": 100.0}}


@pytest.mark.parametrize("plugin", [
    {"__entry__": {"config": {"daily_usd": 0}, "settings": {"prices": LEGACY_PRICES, "default_output_tokens": 1000}}},
    {"__entry__": {"config": {"daily_usd": 0, "prices": LEGACY_PRICES}, "settings": {}}},
    {"__entry__": {"config": {"daily_usd": 0, "prices": LEGACY_PRICES}}},
    {"__entry__": {"config": {"daily_usd": 5}, "settings": {"daily_usd": 0, "prices": LEGACY_PRICES}}},
], indirect=True)
def test_a_limit_in_either_subtree_is_enforced_with_current_settings_winning(plugin):
    provider = Provider()
    assert call(provider) == "held" and provider.calls == 0


@pytest.mark.parametrize("plugin", [
    {"__entry__": {"config": {"daily_usd": 0}, "settings": {"daily_usd": 5, "prices": LEGACY_PRICES}}},
], indirect=True)
def test_current_settings_override_a_legacy_value(plugin):
    provider = Provider()
    assert call(provider) == "ran" and provider.calls == 1


@pytest.mark.parametrize("plugin", [
    {"__entry__": {"settings": None}},
    {"__entry__": {"config": None}},
    {"__entry__": {"settings": {"prices": LEGACY_PRICES}, "config": None}},
    {"__entry__": {"settings": None, "config": {"daily_usd": 0}}},
    {"__entry__": {"settings": {"prices": LEGACY_PRICES}, "config": [{"daily_usd": 0}]}},
    {"__entry__": {"config": "daily_usd: 0"}},
    {"__entry__": {"settings": {"daily_usd": None, "prices": LEGACY_PRICES}}},
    {"__entry__": {"config": {"daily_usd": 0, "day_usd": 1}, "settings": {"prices": LEGACY_PRICES}}},
    {"__entry__": {"config": {"daily_usd": "bad"}, "settings": {"prices": LEGACY_PRICES}}},
], indirect=True)
def test_a_present_subtree_that_is_not_a_mapping_or_an_unreadable_value_holds_the_call(plugin):
    provider = Provider()
    assert call(provider) == "held" and provider.calls == 0


@pytest.mark.parametrize("plugin", [{"__entry__": {}}, {"__entry__": {"enabled": True}}], indirect=True)
def test_no_settings_at_all_means_no_limits_and_the_call_runs(plugin):
    provider = Provider()
    assert call(provider) == "ran" and provider.calls == 1
    assert plugin._handle_cli(SimpleNamespace(json=False)) == 0


@pytest.mark.parametrize("plugin", [{"__entry__": {"config": {"daily_usd": 0}, "settings": {"prices": LEGACY_PRICES}}}],
                         indirect=True)
def test_status_and_admission_read_the_same_merged_settings(plugin, capsys):
    assert plugin._handle_cli(SimpleNamespace(json=False)) == 0
    assert "allowance $0.00" in capsys.readouterr().out


def test_merged_settings_match_get_config_for_every_key_in_every_combination(tmp_path, monkeypatch):
    """Property: for every setting, present in current settings / legacy config / both / neither,
    the plugin reads exactly what Hermes' public ``ctx.get_config(key)`` returns."""
    import json as _json

    from hermes_cli.plugins import discover_plugins, get_plugin_manager

    home = tmp_path / "hermes-home"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    shutil = __import__("shutil")
    shutil.copytree(PLUGIN_DIR, home / "plugins" / "spend-reserve",
                    ignore=shutil.ignore_patterns("tests", "__pycache__", ".pytest_cache"))
    values = {"daily_usd": (0, 2.5), "per_task_usd": (0, 1), "reserves": ({}, {"brief": 0.5}),
              "prices": ({}, LEGACY_PRICES), "allow_unpriced": (False, True), "default_output_tokens": (1, 4096)}
    names = list(values)
    rng = __import__("random").Random(20261214)
    placements = {tuple(rng.choice(("none", "settings", "config", "both")) for _ in names) for _ in range(400)}
    placements |= {tuple(w for _ in names) for w in ("none", "settings", "config", "both")}
    config_path = home / "config.yaml"
    module = None
    for n, placement in enumerate(sorted(placements)):
        settings, legacy = {}, {}
        for name, where in zip(names, placement):
            if where in ("settings", "both"):
                settings[name] = values[name][1]
            if where in ("config", "both"):
                legacy[name] = values[name][0]
        config_path.write_text(_json.dumps({"plugins": {"enabled": ["spend-reserve"], "entries": {
            "spend-reserve": {"settings": settings, "config": legacy}}}}), encoding="utf-8")
        os.utime(config_path, (1_700_000_000 + n, 1_700_000_000 + n))  # a new mtime for the config cache
        if module is None:
            discover_plugins(force=True)
            module = sys.modules[get_plugin_manager()._plugins["spend-reserve"].module.__name__ + ".reserve"]
        merged = module._merged_settings()
        expected = {name: module._CTX.get_config(name, "<missing>") for name in names}
        assert {name: merged.get(name, "<missing>") for name in names} == expected, placement
    discover_plugins(force=True)
    assert len(placements) > 200
