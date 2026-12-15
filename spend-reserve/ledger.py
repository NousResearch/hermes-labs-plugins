"""The spend-reserve ledger: one SQLite file per profile, shared by every process on that home.

Every model call books its estimated cost as a ``held`` row inside one ``BEGIN IMMEDIATE``
transaction that also re-reads what is already spent and in flight, so two callers (threads or
processes) cannot both take the last of an allowance. The row is settled to the actual cost when
the call returns (or its stream ends), or released when it fails or is stopped. A held row stays
held for as long as the process that booked it is alive (``owners.py``); only a row whose owner
exited without settling is given back, however long ago it was booked.

Amounts are local estimates from the rates the user configured. They are not a provider bill and
reserving them reserves nothing at the provider.
"""

from __future__ import annotations

import math
import sqlite3
import time
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

from . import owners as _owners

SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id TEXT PRIMARY KEY,
    period TEXT NOT NULL,
    tree TEXT NOT NULL,
    job TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL,
    model TEXT NOT NULL DEFAULT '',
    estimate REAL NOT NULL DEFAULT 0,
    amount REAL NOT NULL DEFAULT 0,
    state TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    created REAL NOT NULL,
    updated REAL NOT NULL,
    owner TEXT NOT NULL DEFAULT '',
    basis TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS entries_period ON entries(period, state);
CREATE TABLE IF NOT EXISTS lineage (
    child TEXT PRIMARY KEY,
    parent TEXT NOT NULL,
    created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    session TEXT PRIMARY KEY,
    tree TEXT NOT NULL,
    job TEXT NOT NULL DEFAULT '',
    created REAL NOT NULL
);
"""
# How long a call waits for another process's ledger write before it is held (a ledger this
# process cannot reach never lets a call through unbooked).
BUSY_TIMEOUT_MS = 15000
# How far up a delegation chain a call is traced to its top-level session.
_MAX_DEPTH = 32
# Columns added after the first schema; an older ledger file gains them on open.
_LATER_COLUMNS = {"owner": "TEXT NOT NULL DEFAULT ''", "basis": "TEXT NOT NULL DEFAULT ''"}

# A held row counts at its estimate, a settled row at its actual amount; nothing else counts.
_COUNTED = "CASE state WHEN 'held' THEN estimate WHEN 'settled' THEN amount ELSE 0 END"


def _parse_rates(model: str, raw: Any) -> Mapping[str, float]:
    """Both rates, finite and >= 0. A priced entry that cannot be read is an unusable setting, not
    an unpriced model (``allow_unpriced`` must never let a mistyped price through)."""
    if not isinstance(raw, Mapping):
        raise InvalidSettings(f"prices.{model} must be {{input, output}} in USD per million tokens")
    return {name: _amount(f"prices.{model}.{name}", raw.get(name)) for name in ("input", "output")}


SETTING_NAMES = ("daily_usd", "per_task_usd", "reserves", "prices", "allow_unpriced", "default_output_tokens")

# Bigger than any real request; keeps the cost arithmetic finite.
MAX_OUTPUT_TOKENS = 100_000_000


class InvalidSettings(ValueError):
    """A setting spend-reserve cannot read as the limit the user meant."""


def _amount(name: str, value: Any) -> float:
    """A non-negative, finite dollar amount (a number, or a string holding one)."""
    if isinstance(value, bool):
        raise InvalidSettings(f"{name} must be an amount in USD, got {_short(value)}")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        raise InvalidSettings(f"{name} must be an amount in USD, got {_short(value)}") from None
    if not math.isfinite(number) or number < 0:
        raise InvalidSettings(f"{name} must be a finite amount of zero or more, got {_short(value)}")
    return number


def _whole(value: Any) -> bool:
    """An int, or a float holding a whole number (YAML may give ``1000.0``); never a bool. Safe
    for ints too large for a float."""
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, float) and math.isfinite(value) and value.is_integer()


def _short(value: Any) -> str:
    text = repr(value)
    return text if len(text) <= 40 else text[:37] + "..."


def _optional_amount(name: str, value: Any) -> Optional[float]:
    return None if value is None else _amount(name, value)


def _flag(name: str, value: Any) -> bool:
    """YAML booleans, or the strings true/false (a quoted "false" is false)."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in {"true", "false"}:
        return value.strip().lower() == "true"
    raise InvalidSettings(f"{name} must be true or false, got {value!r}")


@dataclass(frozen=True)
class Policy:
    """Parsed ``plugins.entries.spend-reserve.settings``; every limit is optional."""

    daily_usd: Optional[float] = None
    per_task_usd: Optional[float] = None
    reserves: Mapping[str, float] = field(default_factory=dict)
    prices: Mapping[str, Optional[Mapping[str, float]]] = field(default_factory=dict)
    allow_unpriced: bool = False
    default_output_tokens: int = 4096

    @property
    def limited(self) -> bool:
        return self.daily_usd is not None or self.per_task_usd is not None

    @classmethod
    def from_settings(cls, raw: Any) -> Policy:
        """Raises ``InvalidSettings`` naming the first unusable value; the caller holds every call
        until it is fixed (a limit it cannot read is never treated as no limit)."""
        if raw is None:
            raw = {}
        if not isinstance(raw, Mapping):
            raise InvalidSettings(f"settings must be a mapping of setting names to values, got a "
                                  f"{type(raw).__name__}")
        nulls = sorted(str(k) for k, v in raw.items() if v is None)
        if nulls:
            raise InvalidSettings(f"{', '.join(nulls)} is set to null; remove the key for no limit, "
                                  "or give a value")
        unknown = sorted(str(k) for k in raw if k not in SETTING_NAMES)
        if unknown:
            raise InvalidSettings(f"unknown setting(s) {', '.join(unknown)}; known: {', '.join(SETTING_NAMES)}")
        reserves_raw = raw.get("reserves")
        if reserves_raw is None:
            reserves_raw = {}
        if not isinstance(reserves_raw, Mapping):
            raise InvalidSettings("reserves must map job names to amounts")
        reserves = {str(k): _amount(f"reserves.{k}", v) for k, v in reserves_raw.items()}
        raw_prices = raw.get("prices")
        if raw_prices is not None and not isinstance(raw_prices, Mapping):
            raise InvalidSettings("prices must map model names to {input, output}")
        prices = {str(model): _parse_rates(str(model), rates) for model, rates in (raw_prices or {}).items()}
        out = raw.get("default_output_tokens")
        if out is None:
            out = 4096
        elif not _whole(out) or not 0 < out <= MAX_OUTPUT_TOKENS:
            raise InvalidSettings("default_output_tokens must be a whole number from 1 to "
                                  f"{MAX_OUTPUT_TOKENS:,}, got {_short(out)}")
        return cls(
            daily_usd=_optional_amount("daily_usd", raw.get("daily_usd")),
            per_task_usd=_optional_amount("per_task_usd", raw.get("per_task_usd")),
            reserves=reserves, prices=prices,
            allow_unpriced=_flag("allow_unpriced", raw.get("allow_unpriced", False)),
            default_output_tokens=int(out),
        )

    def rates_for(self, model: str) -> Optional[Mapping[str, float]]:
        """The configured per-million rates for *model* (exact name, then the part after the last
        ``/``), or None when the user has not priced it."""
        model = model or ""
        return self.prices.get(model, self.prices.get(model.rsplit("/", 1)[-1]))

    def cost(self, model: str, input_tokens: int, output_tokens: int) -> Optional[float]:
        rates = self.rates_for(model)
        if rates is None:
            return None
        return (input_tokens * rates["input"] + output_tokens * rates["output"]) / 1_000_000


@dataclass(frozen=True)
class Decision:
    granted: bool
    entry_id: str = ""
    reason: str = ""  # "" | "unpriced" | "task" | "reserve" | "daily"
    estimate: float = 0.0
    spent: float = 0.0
    in_flight: float = 0.0
    set_aside: float = 0.0
    task_spent: float = 0.0
    task_in_flight: float = 0.0


def _over(used: float, estimate: float, limit: float) -> bool:
    """A call may bring the total up to the limit exactly. Once nothing is left, every call is
    held, a zero-cost one (an unpriced call let through, a MoA turn's own request) included."""
    eps = 1e-12
    return used + estimate > limit + eps or used >= limit - eps


def today() -> str:
    return datetime.now().astimezone().date().isoformat()


class Ledger:
    """Check-and-book under one write transaction; *connect* opens the profile's ledger file and
    *owners_dir* names the directory of owner locks beside it."""

    def __init__(self, connect: Callable[[], sqlite3.Connection], owners_dir: Callable[[], Path],
                 clock: Callable[[], float] = time.time):
        self._connect = connect
        self._owners_dir = owners_dir
        self._clock = clock

    def _open(self) -> sqlite3.Connection:
        conn = self._connect()
        try:
            conn.isolation_level = None  # explicit BEGIN IMMEDIATE below
            conn.execute(f"PRAGMA busy_timeout = {int(BUSY_TIMEOUT_MS)}")
            # Create and upgrade under one write lock: two processes opening an older ledger
            # cannot both see a column missing and both add it.
            conn.execute("BEGIN IMMEDIATE")
            for statement in SCHEMA.split(";"):
                if statement.strip():
                    conn.execute(statement)
            have = {row[1] for row in conn.execute("PRAGMA table_info(entries)")}
            for name, decl in _LATER_COLUMNS.items():
                if name not in have:
                    conn.execute(f"ALTER TABLE entries ADD COLUMN {name} {decl}")
            conn.execute("COMMIT")
        except BaseException:
            conn.close()
            raise
        return conn

    def _reclaim_abandoned(self, conn: sqlite3.Connection) -> None:
        """Give back holds whose owning process exited without settling them (inside the caller's
        write transaction). A live owner's hold is never touched, however old it is."""
        owners_dir = self._owners_dir()
        dead = [token for (token,) in conn.execute("SELECT DISTINCT owner FROM entries WHERE state = 'held'")
                if not _owners.is_alive(owners_dir, token)]
        now = self._clock()
        for token in dead:
            conn.execute("UPDATE entries SET state = 'released', reason = 'abandoned', updated = ? "
                         "WHERE state = 'held' AND owner = ?", (now, token))

    @staticmethod
    def _sum(conn: sqlite3.Connection, where: str, args: tuple) -> float:
        return float(conn.execute(f"SELECT COALESCE(SUM({_COUNTED}), 0) FROM entries WHERE {where}",
                                  args).fetchone()[0])

    def _unspent_reserves(self, conn: sqlite3.Connection, period: str, policy: Policy,
                          job: str, extra: float) -> float:
        total = 0.0
        for name, reserve in policy.reserves.items():
            used = self._sum(conn, "period = ? AND job = ?", (period, name))
            if name == job:
                used += extra
            total += max(0.0, reserve - used)
        return total

    def admit(self, *, policy: Policy, tree: str, job: str, model: str, estimate: Optional[float],
              kind: str = "call", period: Optional[str] = None) -> Decision:
        """Book *estimate* for one physical request, or refuse it. *job* is the reserved job's name
        when the call works for one (its subagents included), else ``""`` (discretionary work);
        *kind* is ``call`` (main loop) or ``aux`` (an auxiliary task)."""
        period = period or today()
        job = job if job in policy.reserves else ""
        owner = _owners.claim(self._owners_dir())
        conn = self._open()
        try:
            conn.execute("BEGIN IMMEDIATE")
            self._reclaim_abandoned(conn)
            spent = self._sum(conn, "period = ? AND state = 'settled'", (period,))
            in_flight = self._sum(conn, "period = ? AND state = 'held'", (period,))
            set_aside = self._unspent_reserves(conn, period, policy, "", 0.0)
            task_spent = self._sum(conn, "tree = ? AND state = 'settled'", (tree,))
            task_in_flight = self._sum(conn, "tree = ? AND state = 'held'", (tree,))
            task_used = task_spent + task_in_flight
            base = Decision(False, spent=spent, in_flight=in_flight, set_aside=set_aside,
                            task_spent=task_spent, task_in_flight=task_in_flight)
            if estimate is None:
                if policy.limited and not policy.allow_unpriced:
                    self._record_refusal(conn, period, tree, job, kind, model, 0.0, "unpriced")
                    conn.execute("COMMIT")
                    return replace(base, reason="unpriced")
                estimate = 0.0
            reason = ""
            if policy.per_task_usd is not None and _over(task_used, estimate, policy.per_task_usd):
                reason = "task"
            elif policy.daily_usd is not None:
                used = spent + in_flight
                protected = self._unspent_reserves(conn, period, policy, job, estimate)
                if _over(used, estimate, policy.daily_usd):
                    reason = "daily"
                elif _over(used + protected, estimate, policy.daily_usd):
                    reason = "reserve"
            if reason:
                self._record_refusal(conn, period, tree, job, kind, model, estimate, reason)
                conn.execute("COMMIT")
                return replace(base, reason=reason, estimate=estimate)
            entry_id = uuid.uuid4().hex
            now = self._clock()
            conn.execute(
                "INSERT INTO entries (id, period, tree, job, kind, model, estimate, amount, state, "
                "created, updated, owner) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 'held', ?, ?, ?)",
                (entry_id, period, tree, job, kind, model, estimate, now, now, owner))
            conn.execute("COMMIT")
            return replace(base, granted=True, entry_id=entry_id, estimate=estimate)
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def _record_refusal(self, conn, period, tree, job, kind, model, estimate, reason) -> None:
        now = self._clock()
        conn.execute(
            "INSERT INTO entries (id, period, tree, job, kind, model, estimate, amount, state, reason, "
            "created, updated) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 'refused', ?, ?, ?)",
            (uuid.uuid4().hex, period, tree, job, kind, model, estimate, reason, now, now))

    def _write(self, sql: str, args: tuple) -> None:
        conn = self._open()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(sql, args)
            conn.execute("COMMIT")
        finally:
            conn.close()

    def link(self, child: str, parent: str) -> None:
        """Remember that session *child* is a subagent working for session *parent*."""
        if child and parent and child != parent:
            self._write("INSERT OR REPLACE INTO lineage (child, parent, created) VALUES (?, ?, ?)",
                        (child, parent, self._clock()))

    def bind_run(self, session: str, tree: str, job: str) -> None:
        """Remember that top-level *session* is the cron run *tree* (reserve *job*)."""
        if session:
            self._write("INSERT OR IGNORE INTO runs (session, tree, job, created) VALUES (?, ?, ?, ?)",
                        (session, tree, job, self._clock()))

    def resolve(self, session: str) -> tuple[str, str]:
        """``(tree, job)`` for a call from *session*: the cron run its top-level session belongs to,
        else ``session:<top-level session id>``; job is ``""`` outside a reserved cron run."""
        conn = self._open()
        try:
            current, seen = session, {session}
            for _ in range(_MAX_DEPTH):
                run = conn.execute("SELECT tree, job FROM runs WHERE session = ?", (current,)).fetchone()
                if run is not None:
                    return str(run[0]), str(run[1])
                row = conn.execute("SELECT parent FROM lineage WHERE child = ?", (current,)).fetchone()
                if row is None or row[0] in seen:
                    break
                current = str(row[0])
                seen.add(current)
            return f"session:{current}", ""
        finally:
            conn.close()

    def record(self, *, policy: Policy, tree: str, job: str, model: str, kind: str, amount: float,
               basis: str, period: Optional[str] = None) -> None:
        """Count a call that already ran (one nothing could hold beforehand) at *amount*."""
        job = job if job in policy.reserves else ""
        now = self._clock()
        self._write(
            "INSERT INTO entries (id, period, tree, job, kind, model, estimate, amount, state, created, "
            "updated, basis) VALUES (?, ?, ?, ?, ?, ?, 0, ?, 'settled', ?, ?, ?)",
            (uuid.uuid4().hex, period or today(), tree, job, kind, model, max(0.0, amount), now, now, basis))

    def settle(self, entry_id: str, amount: float, basis: str = "usage") -> None:
        """Replace a held estimate with the call's cost: ``basis`` is ``usage`` (the provider
        reported tokens) or ``estimate`` (it did not, e.g. a stream that ended early). Only a held
        row settles, so each physical request is counted once."""
        self._write("UPDATE entries SET state = 'settled', amount = ?, basis = ?, updated = ? "
                    "WHERE id = ? AND state = 'held'", (max(0.0, amount), basis, self._clock(), entry_id))

    def release(self, entry_id: str, reason: str) -> None:
        """Give a held estimate back (the call failed, was stopped, or the provider refused it)."""
        self._write("UPDATE entries SET state = 'released', reason = ?, updated = ? "
                    "WHERE id = ? AND state = 'held'", (reason, self._clock(), entry_id))

    def snapshot(self, policy: Policy, period: Optional[str] = None) -> dict[str, Any]:
        """Today's totals, per reserved job and per refusal reason, for the status report."""
        period = period or today()
        conn = self._open()
        try:
            conn.execute("BEGIN IMMEDIATE")
            self._reclaim_abandoned(conn)
            conn.execute("COMMIT")
            jobs: dict[str, dict[str, Any]] = {}
            for name, reserve in policy.reserves.items():
                used = self._sum(conn, "period = ? AND job = ?", (period, name))
                last = conn.execute(
                    "SELECT state, reason, updated FROM entries WHERE period = ? AND job = ? "
                    "ORDER BY updated DESC LIMIT 1", (period, name)).fetchone()
                jobs[name] = {"reserve": reserve, "used": used, "kept": max(0.0, reserve - used),
                              "last": None if last is None else
                              {"state": last[0], "reason": last[1], "at": last[2]}}
            refusals = dict(conn.execute(
                "SELECT reason, COUNT(*) FROM entries WHERE period = ? AND state = 'refused' "
                "GROUP BY reason", (period,)).fetchall())
            return {
                "period": period,
                "spent": self._sum(conn, "period = ? AND state = 'settled'", (period,)),
                "in_flight": self._sum(conn, "period = ? AND state = 'held'", (period,)),
                "set_aside": sum(float(j["kept"]) for j in jobs.values()),
                "aux": self._sum(conn, "period = ? AND kind = 'aux'", (period,)),
                "settled_at_estimate": conn.execute(
                    "SELECT COUNT(*) FROM entries WHERE period = ? AND state = 'settled' AND basis = 'estimate'",
                    (period,)).fetchone()[0],
                "aux_uncounted": conn.execute(
                    "SELECT COUNT(*) FROM entries WHERE period = ? AND kind = 'aux' AND basis IN "
                    "('no_usage', 'unpriced')", (period,)).fetchone()[0],
                "jobs": jobs, "refusals": refusals,
            }
        finally:
            conn.close()
