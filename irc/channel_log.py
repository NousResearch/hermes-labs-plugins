"""SQLite + FTS5 storage and async writer for opt-in passive IRC channel logging.

Nothing in this module touches disk or starts background work unless channel
logging is explicitly enabled (``IRC_ENABLE_CHANNEL_LOGGING`` or
``platforms.irc.extra.enable_channel_logging``).

Uses stdlib ``sqlite3`` only (WAL mode, ``busy_timeout``, ``COLLATE NOCASE``).
Connections are opened per operation so the gateway's writer thread and the
agent's tool-handler thread never share a handle.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
import os
import sqlite3
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from gateway.platforms._shared import get_scoped_secret as _get_scoped_secret
from hermes_constants import get_hermes_home

logger = logging.getLogger(__name__)

BUSY_TIMEOUT_MS = 5000
DEFAULT_RETENTION_DAYS = 14
DEFAULT_RESULT_LIMIT = 50
MAX_RESULT_LIMIT = 500
MAX_MESSAGE_CHARS = 4000

_FTS_TABLE = "irc_messages_fts"
_YES = frozenset({"1", "true", "yes", "on"})
_NO = frozenset({"0", "false", "no", "off"})
_PRUNE_INTERVAL_SECONDS = 3600.0
_DEFAULT_QUEUE_MAXSIZE = 2048

_SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS irc_messages (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp    REAL    NOT NULL,
    server       TEXT    NOT NULL DEFAULT '',
    channel      TEXT    NOT NULL DEFAULT '' COLLATE NOCASE,
    nick         TEXT    NOT NULL DEFAULT '' COLLATE NOCASE,
    userhost     TEXT    NOT NULL DEFAULT '',
    message      TEXT    NOT NULL DEFAULT '',
    is_addressed INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_irc_messages_channel_ts ON irc_messages(channel, timestamp);
CREATE INDEX IF NOT EXISTS idx_irc_messages_nick_ts ON irc_messages(nick, timestamp);
CREATE INDEX IF NOT EXISTS idx_irc_messages_ts ON irc_messages(timestamp);
"""

_FTS_SQL = f"""
CREATE VIRTUAL TABLE IF NOT EXISTS {_FTS_TABLE} USING fts5(
    message, content='irc_messages', content_rowid='id'
);
CREATE TRIGGER IF NOT EXISTS irc_messages_fts_ai AFTER INSERT ON irc_messages BEGIN
    INSERT INTO {_FTS_TABLE}(rowid, message) VALUES (new.id, new.message);
END;
CREATE TRIGGER IF NOT EXISTS irc_messages_fts_ad AFTER DELETE ON irc_messages BEGIN
    INSERT INTO {_FTS_TABLE}({_FTS_TABLE}, rowid, message)
    VALUES ('delete', old.id, old.message);
END;
"""


# ── Profile-scoped configuration ─────────────────────────────────────────────

def _load_yaml_extra() -> dict[str, Any]:
    """Read the active profile's merged ``irc.extra`` mapping from ``config.yaml``."""
    try:
        from hermes_cli.config import load_config_readonly

        data = load_config_readonly()
    except Exception:
        logger.debug("IRC: could not read config.yaml for channel logging", exc_info=True)
        return {}
    merged: dict[str, Any] = {}
    # Same three locations, lowest precedence first, as gateway/config_loader.merge_platform_sections.
    for keys in (("gateway", "platforms", "irc"), ("platforms", "irc"), ("gateway", "irc")):
        node: Any = data
        for key in keys:
            node = node.get(key) if isinstance(node, dict) else None
        if isinstance(node, dict) and isinstance(node.get("extra"), dict):
            merged.update(node["extra"])
    return merged


def _setting(env: str, key: str, extra: dict[str, Any] | None) -> tuple[Any, str]:
    """Read one profile-scoped setting: scoped env var wins over ``config.yaml`` ``extra``."""
    raw = _get_scoped_secret(env)
    if raw is not None and (text := str(raw).strip()):
        return text, env
    source = extra if extra is not None else _load_yaml_extra()
    return source.get(key), f"platforms.irc.extra.{key}"


def _finite_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def logging_enabled(extra: dict[str, Any] | None = None) -> bool:
    """True only when passive channel logging is explicitly enabled (env overrides config.yaml)."""
    val, where = _setting("IRC_ENABLE_CHANNEL_LOGGING", "enable_channel_logging", extra)
    if val is None:
        return False
    if isinstance(val, bool):
        return val
    word = str(val).strip().lower()
    if word in _YES:
        return True
    if word and word not in _NO:
        logger.warning("IRC: %s=%r is neither yes nor no; channel logging stays off.", where, val)
    return False


def resolve_db_path(extra: dict[str, Any] | None = None) -> Path:
    """Resolve the SQLite log path from scoped env, then config.yaml, then active profile default."""
    val, _ = _setting("IRC_CHANNEL_LOG_DB_PATH", "channel_log_db_path", extra)
    if isinstance(val, (str, os.PathLike)) and (text := str(val).strip()):
        return Path(text).expanduser()
    return Path(get_hermes_home()) / "state" / "irc_channel_logs.db"


def resolve_retention_days(extra: dict[str, Any] | None = None) -> float:
    """Resolve retention window in days (``<= 0`` keeps all history forever)."""
    val, _ = _setting("IRC_CHANNEL_LOG_RETENTION_DAYS", "channel_log_retention_days", extra)
    if val is None or (isinstance(val, str) and not val.strip()):
        return float(DEFAULT_RETENTION_DAYS)
    if (days := _finite_float(val)) is not None:
        return days
    logger.warning("IRC: invalid channel log retention %r; using %s days", val, DEFAULT_RETENTION_DAYS)
    return float(DEFAULT_RETENTION_DAYS)


# ── SQLite connection & schema ───────────────────────────────────────────────

@contextlib.contextmanager
def _connect(db_path: str | os.PathLike[str], *, create: bool = True) -> Iterator[sqlite3.Connection]:
    """Yield a connection; with ``create=True``, pre-create privately (0600) and apply schema."""
    path = Path(db_path)
    created = False
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.close(os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            created = True
        except FileExistsError:
            pass
        except OSError:
            logger.debug("IRC: could not pre-create %s with 0600 permissions", path, exc_info=True)
        conn = sqlite3.connect(str(path), timeout=BUSY_TIMEOUT_MS / 1000.0)
    else:
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=rw", uri=True, timeout=BUSY_TIMEOUT_MS / 1000.0)
    try:
        conn.row_factory = sqlite3.Row
        if create:
            conn.executescript(_SCHEMA_SQL)
            try:
                conn.executescript(_FTS_SQL)
            except sqlite3.OperationalError as exc:
                logger.debug("IRC: FTS5 unavailable (%s); falling back to LIKE search", exc)
        yield conn
        conn.commit()
        if created:
            for suffix in ("-wal", "-shm"):
                with contextlib.suppress(OSError):
                    os.chmod(str(path) + suffix, 0o600)
    finally:
        conn.close()


# ── Writes & retention ───────────────────────────────────────────────────────

def log_message(
    db_path: str | os.PathLike[str],
    server: str = "",
    channel: str = "",
    nick: str = "",
    userhost: str = "",
    message: str = "",
    is_addressed: bool = False,
    timestamp: float | None = None,
) -> int | None:
    """Append one PRIVMSG record; returns its rowid or None on failure (never raises)."""
    try:
        with _connect(db_path, create=True) as conn:
            cur = conn.execute(
                "INSERT INTO irc_messages "
                "(timestamp, server, channel, nick, userhost, message, is_addressed) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    float(timestamp if timestamp is not None else time.time()),
                    str(server or ""),
                    str(channel or ""),
                    str(nick or ""),
                    str(userhost or ""),
                    str(message or "")[:MAX_MESSAGE_CHARS],
                    1 if is_addressed else 0,
                ),
            )
            return int(cur.lastrowid) if cur.lastrowid is not None else None
    except Exception:
        logger.warning("IRC: failed to write channel log message", exc_info=True)
        return None


def prune_old_records(
    db_path: str | os.PathLike[str],
    retention_days: float = DEFAULT_RETENTION_DAYS,
) -> int:
    """Delete records older than ``retention_days`` (``<= 0`` keeps everything); never raises."""
    days = _finite_float(retention_days)
    if days is None or days <= 0 or not Path(db_path).exists():
        return 0
    cutoff = time.time() - days * 86400.0
    try:
        with _connect(db_path, create=False) as conn:
            cur = conn.execute("DELETE FROM irc_messages WHERE timestamp < ?", (cutoff,))
            return int(cur.rowcount or 0)
    except Exception:
        logger.warning("IRC: failed to prune channel log", exc_info=True)
        return 0


# ── Reads ────────────────────────────────────────────────────────────────────

def _clamp_limit(limit: Any) -> int:
    if isinstance(limit, bool):
        return DEFAULT_RESULT_LIMIT
    try:
        value = int(limit)
    except (TypeError, ValueError):
        return DEFAULT_RESULT_LIMIT
    return DEFAULT_RESULT_LIMIT if value <= 0 else min(value, MAX_RESULT_LIMIT)


def _filters(
    channel: str | None = None,
    nick: str | None = None,
    hours: float | None = None,
) -> tuple[list[str], list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if channel and (ch := str(channel).strip()):
        clauses.append("m.channel = ?")
        params.append(ch)
    if nick and (nk := str(nick).strip()):
        clauses.append("m.nick = ?")
        params.append(nk)
    if (window := _finite_float(hours)) is not None and window > 0:
        clauses.append("m.timestamp >= ?")
        params.append(time.time() - window * 3600.0)
    return clauses, params


def _rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [{**dict(row), "is_addressed": bool(row["is_addressed"])} for row in rows]


def query_history(
    db_path: str | os.PathLike[str],
    channel: str | None = None,
    limit: int = DEFAULT_RESULT_LIMIT,
    hours: float | None = None,
    nick: str | None = None,
) -> list[dict[str, Any]]:
    """Return the most recent matching messages in chronological (oldest-first) order."""
    if not Path(db_path).exists():
        return []
    clauses, params = _filters(channel, nick, hours)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"SELECT m.* FROM irc_messages m {where} ORDER BY m.timestamp DESC, m.id DESC LIMIT ?"
    try:
        with _connect(db_path, create=False) as conn:
            rows = conn.execute(sql, [*params, _clamp_limit(limit)]).fetchall()
    except Exception:
        logger.warning("IRC: channel log history query failed", exc_info=True)
        return []
    return _rows_to_dicts(list(reversed(rows)))


def search_messages(
    db_path: str | os.PathLike[str],
    query: str,
    channel: str | None = None,
    nick: str | None = None,
    hours: float | None = None,
    limit: int = DEFAULT_RESULT_LIMIT,
) -> list[dict[str, Any]]:
    """Search logged messages newest-first via FTS5, falling back to escaped LIKE."""
    text = (query or "").strip()
    if not text or not Path(db_path).exists():
        return []

    clamped = _clamp_limit(limit)
    clauses, params = _filters(channel, nick, hours)
    tail = (" AND " + " AND ".join(clauses)) if clauses else ""

    try:
        with _connect(db_path, create=False) as conn:
            rows: list[sqlite3.Row] | None = None
            fts_sql = (
                f"SELECT m.* FROM irc_messages m "
                f"JOIN {_FTS_TABLE} f ON f.rowid = m.id "
                f"WHERE {_FTS_TABLE} MATCH ?{tail} "
                "ORDER BY m.timestamp DESC, m.id DESC LIMIT ?"
            )
            try:
                rows = conn.execute(fts_sql, [text, *params, clamped]).fetchall()
            except sqlite3.OperationalError as exc:
                logger.debug("IRC: FTS5 query %r failed (%s); falling back to LIKE", text, exc)
            if rows is None:
                like_sql = (
                    f"SELECT m.* FROM irc_messages m "
                    f"WHERE m.message LIKE ? ESCAPE '\\'{tail} "
                    "ORDER BY m.timestamp DESC, m.id DESC LIMIT ?"
                )
                escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                rows = conn.execute(like_sql, [f"%{escaped}%", *params, clamped]).fetchall()
    except Exception:
        logger.warning("IRC: channel log search failed", exc_info=True)
        return []
    return _rows_to_dicts(rows)


# ── Non-blocking bounded writer ──────────────────────────────────────────────

class ChannelLogWorker:
    """Bounded async writer keeping SQLite I/O off the IRC receive loop."""

    def __init__(self, db_path: Path, retention_days: float, *, maxsize: int = _DEFAULT_QUEUE_MAXSIZE) -> None:
        self.db_path = db_path
        self.retention_days = retention_days
        self._queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=maxsize)
        self._task: asyncio.Task[None] | None = None
        self._last_prune: float | None = None

    def enqueue(self, **record: Any) -> None:
        """Non-blocking best-effort enqueue; sheds records instead of stalling IRC."""
        try:
            if self._task is None or self._task.done():
                self._task = asyncio.create_task(self._run())
            self._queue.put_nowait(record)
        except asyncio.QueueFull:
            logger.warning("IRC: channel log queue full; shedding record")
        except Exception:
            logger.debug("IRC: channel log enqueue failed", exc_info=True)

    async def _run(self) -> None:
        while True:
            record = await self._queue.get()
            try:
                await asyncio.to_thread(log_message, self.db_path, **record)
                if self.retention_days > 0:
                    now = time.monotonic()
                    if self._last_prune is None or (now - self._last_prune) >= _PRUNE_INTERVAL_SECONDS:
                        self._last_prune = now
                        await asyncio.to_thread(prune_old_records, self.db_path, self.retention_days)
            except Exception:
                logger.debug("IRC: channel log worker failed on record", exc_info=True)
            finally:
                self._queue.task_done()

    async def close(self, timeout: float = 2.0) -> None:
        """Flush queued writes within ``timeout`` seconds and stop the worker task."""
        if self._task is None:
            return
        if not self._task.done():
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._queue.join(), timeout=timeout)
        self._task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._task
        self._task = None
        self._queue = asyncio.Queue(maxsize=self._queue.maxsize)
