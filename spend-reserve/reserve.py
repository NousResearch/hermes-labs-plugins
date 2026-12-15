"""spend-reserve: an opt-in local spend allowance with reserves for named scheduled jobs.

Every main-loop model call passes through ``llm_execution`` middleware: its estimated cost is
booked against today's allowance before the provider is called, then settled to the actual cost
(or released when the call fails or is stopped). A call that would break a limit is replaced by a
finished assistant reply saying why (``replies.py``), so it never reaches the provider, is not
retried and is not sent to a fallback. Money set aside for a named cron job (and the subagents it
starts) is not available to ad hoc chats or other jobs. An optional per-run limit counts a whole
delegation tree, retries included: the ``subagent_start`` hook records which session each subagent
works for, and a cron run's top-level session is bound to its run when it first books.

Auxiliary calls (titles, compression, vision, MoA reference/aggregator calls, cache keep-alives)
have no admission point a plugin can use on current Hermes, so they are COUNTED after they run
(``post_auxiliary_call``) and never held. Their spend still counts toward every limit, so the
next main-loop call is checked against it.

All amounts are local estimates from the rates configured under ``prices``. Nothing here
reserves capacity at a provider or caps a provider bill.
"""

from __future__ import annotations

import logging
import math
import os
from typing import Any, Optional

from . import ledger as _ledger
from . import replies as _replies

logger = logging.getLogger(__name__)

PLUGIN_NAME = "spend-reserve"
_CTX: Any = None


def _connect():
    from plugins.plugin_storage import plugin_db

    return plugin_db(PLUGIN_NAME, "ledger.db")


def _owners_dir():
    from plugins.plugin_storage import plugin_data_dir

    return plugin_data_dir(PLUGIN_NAME) / "owners"


LEDGER = _ledger.Ledger(_connect, _owners_dir)

def _raw_settings() -> Any:
    """This plugin's settings entry exactly as configured (``plugins.entries.<id>.settings``, else the
    legacy ``config`` subtree), read through Hermes' public read-only config. Per-key
    ``ctx.get_config`` cannot see a malformed shape (a list reads as "no setting", i.e. no limit)."""
    from hermes_cli.config import load_config_readonly

    plugins = (load_config_readonly() or {}).get("plugins")
    if plugins is None:
        return None
    if not isinstance(plugins, dict):
        raise _ledger.InvalidSettings("plugins must be a mapping")
    entries = plugins.get("entries")
    if entries is None:
        return None
    if not isinstance(entries, dict):
        raise _ledger.InvalidSettings("plugins.entries must be a mapping")
    plugin_id = str(getattr(_CTX, "plugin_id", "") or PLUGIN_NAME)
    entry = entries.get(plugin_id, entries.get(PLUGIN_NAME))
    if entry is None:
        return None
    if not isinstance(entry, dict):
        raise _ledger.InvalidSettings(f"plugins.entries.{plugin_id} must be a mapping")
    return entry["settings"] if "settings" in entry else entry.get("config")


def _policy() -> _ledger.Policy:
    """Raises ``ledger.InvalidSettings`` for a setting it cannot read. The settings are never
    mutated (the read-only config is Hermes' shared cache)."""
    return _ledger.Policy.from_settings(_raw_settings())


def _cron_run() -> Any:
    return _CTX.current_cron_execution() if _CTX is not None else None


def _identity(session_id: str, policy: _ledger.Policy) -> tuple[str, str]:
    """``(tree, job)``: the run or top-level session this call works for, and the reserve it
    draws on (the cron job's name or id as listed under ``reserves``, else ``""``)."""
    run = _cron_run()
    if run is not None:
        job = next((key for key in (str(run.job_name), str(run.job_id)) if key in policy.reserves), "")
        tree = f"cron:{run.execution_id}"
        LEDGER.bind_run(session_id, tree, job)  # its subagents resolve to this run through lineage
        return tree, job
    if not session_id:
        return "session:", ""
    tree, job = LEDGER.resolve(session_id)
    return tree, job if job in policy.reserves else ""


def _chars(value: Any) -> int:
    if isinstance(value, str):
        return len(value)
    if isinstance(value, dict):
        return sum(_chars(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return sum(_chars(v) for v in value)
    return 0


def _estimate(policy: _ledger.Policy, request: dict, model: str) -> Optional[float]:
    """Request size at ~4 characters per token plus the output it may produce."""
    sent = sum(_chars(request.get(key)) for key in ("messages", "input", "system", "instructions", "tools"))
    out = next((value for key in ("max_tokens", "max_completion_tokens", "max_output_tokens")
                if not isinstance(value := request.get(key), bool) and isinstance(value, (int, float))
                and math.isfinite(value) and value > 0), policy.default_output_tokens)
    return policy.cost(model, sent // 4, int(out))


def _count(usage: Any, name: str) -> Optional[int]:
    """A reported whole token count >= 0 (an explicit 0 included); None when absent or unusable."""
    value = usage.get(name) if isinstance(usage, dict) else getattr(usage, name, None)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return -1
    if isinstance(value, float) and not (math.isfinite(value) and value.is_integer()):
        return -1
    return int(value) if value >= 0 else -1


def _usage_tokens(usage: Any) -> Optional[tuple[int, int]]:
    """``(input, output)`` tokens the provider reported, or None unless it reported BOTH as whole
    counts >= 0 (``{}``, a ``total_tokens``-only usage, a missing side, or a negative, fractional,
    non-finite or boolean value): such a call counts at its estimate, never at zero."""
    if usage is None:
        return None
    sent = _count(usage, "prompt_tokens")
    if sent is None:
        sent = _count(usage, "input_tokens")
        if sent is not None and sent >= 0:
            for extra in ("cache_read_input_tokens", "cache_creation_input_tokens"):
                more = _count(usage, extra)
                if more is not None:
                    sent = more + sent if more >= 0 else -1
                    if sent < 0:
                        break
    out = _count(usage, "completion_tokens")
    if out is None:
        out = _count(usage, "output_tokens")
    if sent is None or out is None:
        return None
    if sent < 0 or out < 0:
        logger.warning("spend-reserve: provider usage is not a whole token count; counting the estimate")
        return None
    return sent, out


def _provider_exhausted(exc: BaseException) -> bool:
    """A provider refusal for quota/rate: the error or anything in its cause chain (inside the
    middleware chain ``next_call`` re-raises the provider's error wrapped, with it as the cause)."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        status = (getattr(current, "status_code", None)
                  or getattr(getattr(current, "response", None), "status_code", None))
        text = f"{type(current).__name__} {current}".lower()
        if status == 429 or "ratelimit" in text or "rate limit" in text or "quota" in text:
            return True
        current = current.__cause__
    return False


def _money(value: float) -> str:
    return f"${value:,.2f}" if value >= 0.01 or value == 0 else f"${value:,.4f}"


# Cron's own failure verdict: an exact, standalone first line (cron/scheduler_turn_verdict.py).
CRON_FAILURE_MARKER = "[CRON_FAILURE]"


def _for_this_turn(text: str) -> str:
    """A held top-level cron run must be recorded as failed, not as a delivered result; a
    delegated child (cron identity hidden) hands the reason to its parent unmarked."""
    try:
        in_cron = _cron_run() is not None
    except Exception:
        in_cron = False
    return f"{CRON_FAILURE_MARKER}\n{text}" if in_cron else text


def held_text(decision: _ledger.Decision, policy: _ledger.Policy, model: str) -> str:
    """What the agent (and so the user) reads instead of a reply when a call is held."""
    if decision.reason == "unpriced":
        return (f"Held for review by spend-reserve: no rate is configured for model '{model}', so this "
                "call's cost cannot be estimated. Set both input and output prices (zero if free), or set "
                "allow_unpriced: true to let unpriced calls through.")
    if decision.reason == "task":
        return (f"Held by spend-reserve: run limit {_money(policy.per_task_usd or 0)} "
                f"(subagents and retries included) | spent {_money(decision.task_spent)} | in flight "
                f"{_money(decision.task_in_flight)} | this call ~{_money(decision.estimate)}.")
    lead = ("today's allowance is used up" if decision.reason == "daily"
            else "the rest of today's allowance is set aside for scheduled jobs")
    return (f"Held by spend-reserve: {lead}.\nAllowance {_money(policy.daily_usd or 0)} | spent "
            f"{_money(decision.spent)} | in flight {_money(decision.in_flight)} | set aside "
            f"{_money(decision.set_aside)} | this call ~{_money(decision.estimate)} "
            "(local estimates, not a provider bill)")


def _settle_response(entry_id: str, policy: _ledger.Policy, model: str, estimate: float, response: Any) -> None:
    tokens = _usage_tokens(getattr(response, "usage", None))
    actual = policy.cost(model, *tokens) if tokens else None
    if actual is None:
        LEDGER.settle(entry_id, estimate, basis="estimate")
    else:
        LEDGER.settle(entry_id, actual)


# Providers with no wire of their own: the MoA preset's main-loop request fans out into reference
# and aggregator requests that run as auxiliary calls, which are counted after they run. The
# virtual request itself is admitted at zero cost, so it is held only once a limit is already used.
_VIRTUAL_PROVIDERS = frozenset({"moa"})


def reserve_call(*, request: dict, next_call, session_id: str = "", model: str = "", provider: str = "",
                 api_mode: str = "", **_: Any) -> Any:
    """``llm_execution`` middleware: book, call, settle; or replace the call with a held reply in
    the session's API shape without contacting the provider."""
    model = str(request.get("model") or model or "")
    virtual = str(provider or "") in _VIRTUAL_PROVIDERS
    # Admission: ANY error before dispatch holds the call (fail closed); nothing is sent unbooked.
    try:
        policy = _policy()
    except _ledger.InvalidSettings as exc:
        logger.warning("spend-reserve held a call: unusable setting (%s)", exc)
        return _held(api_mode, model,
                     f"Held by spend-reserve: a setting cannot be read ({exc}). Every model call is held until "
                     "plugins.entries.spend-reserve.settings is fixed or the plugin is disabled.")
    except Exception as exc:
        logger.warning("spend-reserve held a call: settings unreadable (%s: %s)", type(exc).__name__, exc)
        return _held(api_mode, model,
                     f"Held by spend-reserve: its settings could not be read ({type(exc).__name__}). Every model "
                     "call is held until this is fixed or the plugin is disabled.")
    try:
        tree, job = _identity(str(session_id or ""), policy)
        estimate = 0.0 if virtual else _estimate(policy, request, model)
        decision = LEDGER.admit(policy=policy, tree=tree, job=job, model=model, kind="call", estimate=estimate)
        text = None if decision.granted else held_text(decision, policy, model)
    except Exception as exc:  # the call cannot be booked: hold it rather than send it unbooked
        logger.warning("spend-reserve held a call: could not book it (%s: %s)", type(exc).__name__, exc)
        return _held(api_mode, model,
                     f"Held by spend-reserve: this call could not be booked ({type(exc).__name__}; the spend "
                     "ledger may be busy or unreadable). Try again shortly.")
    if text is not None:
        logger.info("spend-reserve held a call (%s) for %s", decision.reason, tree)
        return _held(api_mode, model, text)
    # Dispatch exactly once. Bookkeeping after this point never raises into core (an error raised
    # here could make core try the provider again): it is logged, and the provider's own result or
    # error is what the caller gets.
    try:
        response = next_call(request)
    except BaseException as exc:
        try:
            LEDGER.release(decision.entry_id, "provider_exhausted" if _provider_exhausted(exc) else "stopped")
        except Exception as book_exc:
            logger.warning("spend-reserve could not release a booking (%s); it is freed when this process "
                           "exits", book_exc)
        raise
    try:
        if virtual:
            LEDGER.settle(decision.entry_id, 0.0, basis="virtual")  # its physical calls are counted as aux
        else:
            _settle_response(decision.entry_id, policy, model, decision.estimate, response)
    except Exception as book_exc:
        logger.warning("spend-reserve could not settle a call (%s); its booking stays held at the estimate "
                       "until this process exits", book_exc)
    return response


def _held(api_mode: str, model: str, text: str) -> Any:
    return _replies.held_response(api_mode, _for_this_turn(text), model)


# Auxiliary attempts that are really main-loop requests of a plugin session fork: those already
# passed ``llm_execution`` and were booked there.
_ALREADY_BOOKED_AUX = frozenset({"plugin_fork"})


def count_aux_call(*, aux_task: str = "", session_id: str = "", model: str = "", usage: Any = None,
                   error: Any = None, **_: Any) -> None:
    """``post_auxiliary_call`` observer: count a finished auxiliary attempt at its reported usage.
    Nothing can hold an auxiliary call on current Hermes; this only makes its spend visible to the
    limits the next main-loop call is checked against."""
    if aux_task in _ALREADY_BOOKED_AUX or error:
        return
    try:
        policy = _policy()
    except Exception:
        return  # main-loop calls are all held until the settings are fixed
    tree, job = _identity(str(session_id or ""), policy)
    tokens = _usage_tokens(usage)
    amount = policy.cost(str(model or ""), *tokens) if tokens else None
    if amount is None:
        basis = "no_usage" if tokens is None else "unpriced"
        amount = 0.0
    else:
        basis = "usage"
    LEDGER.record(policy=policy, tree=tree, job=job, model=str(model or ""), kind="aux",
                  amount=amount, basis=basis)


def link_subagent(*, parent_session_id: str = "", child_session_id: str = "", **_: Any) -> None:
    """``subagent_start`` observer: the child's calls count against the run its parent works for."""
    LEDGER.link(str(child_session_id or ""), str(parent_session_id or ""))


_REFUSAL_LABELS = {
    "reserve": "ad hoc work held to protect a reserve",
    "daily": "held: allowance used up",
    "task": "held: per-run limit reached",
    "unpriced": "held for review: model has no configured rate",
}


def render_status(snap: dict, policy: _ledger.Policy) -> str:
    lines = ["Spend reserve (local estimates from your configured rates; not a provider bill)"]
    totals = [f"spent {_money(snap['spent'])}", f"in flight {_money(snap['in_flight'])}",
              f"set aside {_money(snap['set_aside'])}"]
    if policy.daily_usd is None:
        totals.insert(0, "no daily allowance")
    else:
        free = max(0.0, policy.daily_usd - snap["spent"] - snap["in_flight"] - snap["set_aside"])
        totals = [f"allowance {_money(policy.daily_usd)}", *totals, f"free for ad hoc work {_money(free)}"]
    lines.append(f"{snap['period']}  " + " | ".join(totals))
    if snap["aux"] or snap["aux_uncounted"]:
        lines.append(f"Auxiliary calls (titles, compression, vision, MoA, ...) {_money(snap['aux'])} of the "
                     "above, counted after they ran: spend-reserve cannot hold them")
    if snap["aux_uncounted"]:
        lines.append(f"  {snap['aux_uncounted']} auxiliary call(s) reported no usage or have no configured "
                     "rate and are not counted")
    if snap["settled_at_estimate"]:
        lines.append(f"{snap['settled_at_estimate']} call(s) reported no usage and count at their estimate")
    if policy.per_task_usd is not None:
        lines.append(f"Per-run limit {_money(policy.per_task_usd)}: one top-level session or cron run, "
                     "subagents and retries included")
    if snap["jobs"]:
        lines.append("Reserved jobs (a reserve keeps local allowance; it does not reserve provider capacity):")
    for name, job in snap["jobs"].items():
        lines.append(f"  {name}  reserve {_money(job['reserve'])} | used {_money(job['used'])} | "
                     f"kept {_money(job['kept'])}")
        if (job["last"] or {}).get("reason") == "provider_exhausted":
            lines.append("    held by the provider: out of quota. Local reserve kept; "
                         "provider capacity is not guaranteed.")
    if snap["refusals"]:
        lines.append("Held calls today:")
    for reason, count in sorted(snap["refusals"].items()):
        lines.append(f"  {count} x {_REFUSAL_LABELS.get(reason, reason)}")
    return "\n".join(lines)


def _setup_cli(parser) -> None:
    sub = parser.add_subparsers(dest="spend_reserve_action")
    status = sub.add_parser("status", help="Show today's allowance, reserves, in-flight holds and refusals")
    status.add_argument("--json", action="store_true", help="Print the ledger snapshot as JSON")


def _handle_cli(args) -> int:
    import json

    try:
        policy = _policy()
    except Exception as exc:
        print(f"spend-reserve: a setting cannot be read ({exc}); every model call is held until it is fixed.")
        return 1
    snap = LEDGER.snapshot(policy)
    print(json.dumps(snap, indent=2) if getattr(args, "json", False) else render_status(snap, policy))
    return 0


# Hermes sets this in the plugin host process. Not part of the published plugin API: used only
# as a fallback when the public config read cannot say (see ``_in_plugin_host``).
_HOST_PROCESS_ENV = "HERMES_PLUGIN_HOST_PROCESS"

HOST_BLOCK_TEXT = (
    "Held by spend-reserve: this profile runs plugins with plugins.isolation: host, where spend-reserve "
    "cannot book or hold model calls, so NO spend limit is enforced and every turn is held instead. "
    "Set plugins.isolation: in_process to enforce the limits, or disable spend-reserve "
    "(hermes plugins disable spend-reserve) to run without them.")


def _in_plugin_host() -> bool:
    """True when this copy runs in the plugin host. Public signal first: ``plugins.isolation`` from
    Hermes' read-only config (user-installed plugins load ONLY in the host when it is ``host``).
    Residual: Hermes' host-process environment marker, for a host whose config read differs."""
    try:
        from hermes_cli.config import load_config_readonly

        plugins = (load_config_readonly() or {}).get("plugins")
        mode = plugins.get("isolation") if isinstance(plugins, dict) else None
        if str(mode or "").strip().lower().replace("-", "_") == "host":
            return True
    except Exception:
        pass
    return os.environ.get(_HOST_PROCESS_ENV) == "1"


def block_turn_in_host(**_: Any) -> dict:
    """``pre_llm_call`` under ``plugins.isolation: host``: stop the turn before any model call.
    A top-level cron run is recorded as failed. Nothing is booked or counted here."""
    try:
        in_cron = _CTX is not None and _CTX.current_cron_execution() is not None
    except Exception:
        in_cron = False
    return {"action": "block",
            "message": f"{CRON_FAILURE_MARKER}\n{HOST_BLOCK_TEXT}" if in_cron else HOST_BLOCK_TEXT}


def register(ctx) -> None:
    global _CTX
    _CTX = ctx
    if _in_plugin_host():
        # Across the host boundary a held reply does not reach the agent loop as a response and a
        # booking cannot follow its call, so this plugin cannot enforce anything here. It blocks
        # every turn with the reason instead of looking enabled while enforcing nothing; the
        # user's isolation choice is left as it is.
        logger.warning("spend-reserve: plugins.isolation is host; every turn is held (no spend limit "
                       "can be enforced there). Set plugins.isolation: in_process or disable the plugin.")
        ctx.register_hook("pre_llm_call", block_turn_in_host)
        return
    ctx.register_middleware("llm_execution", reserve_call)
    ctx.register_hook("subagent_start", link_subagent)
    ctx.register_hook("post_auxiliary_call", count_aux_call)
    ctx.register_cli_command(PLUGIN_NAME, "Local spend allowance and job reserves", _setup_cli, _handle_cli,
                             description="Show the spend-reserve ledger for this profile.")
