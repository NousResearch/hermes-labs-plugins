"""The Hermes side of Market Desk: settings, the worker's environment, and calls into the worker.

Shared by the agent tools, the ``hermes market-desk`` command and the page's API. Nothing here imports the data
libraries; they live in the worker's own environment (``runtime/``), which only an explicit Setup installs.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import os
import queue
import re
import secrets
import subprocess
import sys
import threading
from pathlib import Path

NAME = "market-desk"
RUNTIME = Path(__file__).resolve().parent / "runtime"
WATCHLIST = ["NVDA", "AMD", "AVGO", "TSM", "MSFT", "AAPL", "GOOGL", "JPM"]
TABLE_FILES = (".csv", ".tsv", ".parquet")
TEXT_FILES = (".pdf", ".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".odt", ".rtf", ".epub", ".html", ".htm", ".md", ".txt")
MAX_FILE = 50 * 1024 * 1024
NOT_READY = ("Market Desk's data tools are not installed yet. Ask the user to open Market Desk in Hermes Desktop and press "
             "Install, or to run `hermes market-desk setup --email you@example.com` in a terminal.")
# Everything else in the environment, API keys included, stays out of the worker.
_PASS_ENV = ("PATH", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "TEMP", "TMP",
             "TMPDIR", "LANG", "LC_ALL", "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "HTTP_PROXY", "HTTPS_PROXY",
             "ALL_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "all_proxy", "no_proxy")


class DeskError(Exception):
    """A message safe to show as it is."""


def data_dir() -> Path:
    from plugins.plugin_storage import plugin_data_dir

    return plugin_data_dir(NAME)


# ---- settings --------------------------------------------------------------------------------------------------------


def settings() -> dict:
    try:
        saved = json.loads((data_dir() / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    return {"email": str(saved.get("email") or ""), "watchlist": list(saved.get("watchlist") or WATCHLIST)}


def save_settings(email: str | None = None, watchlist: list | None = None) -> dict:
    from utils import atomic_json_write

    now = settings()
    if email is not None:
        email = email.strip()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise DeskError("That does not look like an email address.")
        if "noreply" in email.lower() or "no-reply" in email.lower():
            raise DeskError("The SEC refuses no-reply addresses. Use one you can be reached at.")
        now["email"] = email
    if watchlist is not None:
        symbols = list(dict.fromkeys(str(s).strip().upper() for s in watchlist if str(s).strip()))
        bad = [s for s in symbols if not re.fullmatch(r"\^?[A-Z0-9][A-Z0-9.=\-]{0,14}", s)]
        if bad:
            raise DeskError(f"Not a ticker symbol: {', '.join(bad)}")
        if not 1 <= len(symbols) <= 20:
            raise DeskError("Keep between 1 and 20 symbols on the list.")
        now["watchlist"] = symbols
    atomic_json_write(data_dir() / "settings.json", now)
    return now


# ---- the Board page ----------------------------------------------------------------------------------------------------

PANELS = {"price_chart": "candles for one symbol", "watchlist": "the watchlist with today's candles",
          "market_map": "every company of an index as a block: size is market value, colour is today's move",
          "money_flow": "one company's revenue down to net income", "monthly_returns": "every month since 1999",
          "headlines": "news about one company", "yields": "Treasury yields",
          "filing_search": "ranked passages for some words", "filing_page": "a company's income statement as filed",
          "compare": "one figure across companies", "query": "a SQL query as bars or a table",
          "answer": "the last sourced answer", "run_timing": "how long each step of the last answer took",
          "tool_calls": "the tools the last answer used", "code": "code and SQL the last answer ran"}
_board_lock = threading.Lock()


def _board_file() -> Path:
    return data_dir() / "board.json"


def _read_board() -> dict:
    try:
        saved = json.loads(_board_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    layout = saved.get("layout")
    return {"layout": layout if isinstance(layout, dict) else None, "pending": list(saved.get("pending") or []),
            "rev": int(saved.get("rev") or 0), "gone": list(saved.get("gone") or [])}


def board() -> dict:
    with _board_lock:
        return _read_board()


def save_board(layout: dict, placed: list, rev: int) -> dict:
    """Save the page's layout, unless another window saved since it read revision ``rev``: then the page must read again.

    ``placed`` names the panels Hermes asked for that the page has now put somewhere. One Hermes removed stays removed."""
    from utils import atomic_json_write

    boards = layout.get("boards") if isinstance(layout, dict) else None
    if not isinstance(boards, list) or not 1 <= len(boards) <= 20 or len(json.dumps(layout)) > 400_000:
        raise DeskError("That board layout cannot be saved.")
    with _board_lock:
        now = _read_board()
        if rev != now["rev"]:
            return {"ok": False}
        for b in boards:
            b["p"] = [p for p in b["p"] if p["id"] not in now["gone"]]
        left = [p for p in now["pending"] if p["id"] not in placed]
        atomic_json_write(_board_file(), {**now, "layout": layout, "pending": left, "rev": rev + 1})
    return {"ok": True, "rev": rev + 1}


def add_panel(kind: str, options: dict) -> dict:
    """Queue a panel for the page to place in the first gap it fits."""
    from utils import atomic_json_write

    panel = {"id": secrets.token_hex(5), "t": kind, "cfg": options}
    with _board_lock:
        now = _read_board()
        if len(now["pending"]) >= 24:
            raise DeskError("24 panels are already waiting. Ask the user to open Market Desk's Board first.")
        atomic_json_write(_board_file(), {**now, "pending": [*now["pending"], panel]})
    return panel


def panels() -> list[dict]:
    """Every panel as the user sees it now: a company panel shows its lock, or the company its board follows."""
    now, placed = board(), []
    for b in (now["layout"] or {}).get("boards", []):
        for p in b.get("p", []):
            cfg = dict(p.get("cfg") or {})
            if p["t"] in ("price_chart", "money_flow", "headlines", "filing_page", "filing_search"):
                cfg["symbol"] = p.get("pin") or (p["t"] == "price_chart" and b.get("look")) or b.get("sym")
            placed.append({**p, "cfg": cfg, "board": b.get("n", "")})
    return [{"id": p["id"], "panel": p["t"], "board": p.get("board", "waiting to be placed"),
             **{k: v for k, v in (p.get("cfg") or {}).items() if k in ("symbol", "symbols", "title", "query", "figure")}}
            for p in placed + now["pending"]]


def remove_panel(key: str) -> None:
    from utils import atomic_json_write

    with _board_lock:
        now = _read_board()
        lists = [b["p"] for b in (now["layout"] or {}).get("boards", [])] + [now["pending"]]
        if not any(p["id"] == key for held in lists for p in held):
            raise DeskError(f"There is no panel {key!r}. Use action list to see them.")
        for held in lists:
            held[:] = [p for p in held if p["id"] != key]
        atomic_json_write(_board_file(), {**now, "gone": [*now["gone"], key][-200:]})


# ---- the worker's environment ----------------------------------------------------------------------------------------


def _env_root() -> Path:
    from hermes_constants import get_default_hermes_root

    return get_default_hermes_root() / "environments" / NAME  # one copy, shared by every agent


def python() -> Path | None:
    from pm import environment_python

    try:
        return environment_python(NAME, root=_env_root())
    except Exception:
        return None


_install_lock = threading.Lock()
_install: dict = {"state": "idle", "error": ""}


def install() -> Path:
    """Build the locked environment through Hermes' own package manager. Raises DeskError in plain words."""
    from pm import ensure_project_environment

    with _install_lock:
        _install.update(state="installing", error="")
        try:
            path = ensure_project_environment(NAME, RUNTIME, root=_env_root(), explicit=True)
        except Exception as exc:
            _install.update(state="failed", error=str(exc)[-400:])
            raise DeskError(f"The data tools could not be installed: {str(exc)[-400:]}") from exc
        _install.update(state="idle", error="")
        return path


def install_in_background() -> None:
    if _install["state"] != "installing":
        _install.update(state="installing", error="")

        def run():
            try:
                install()
            except DeskError:
                pass  # kept in _install for the page

        threading.Thread(target=run, name="market-desk-install", daemon=True).start()


def status() -> dict:
    return {**settings(), "ready": python() is not None, "install": _install["state"], "error": _install["error"]}


# ---- worker ----------------------------------------------------------------------------------------------------------


class _Worker:
    def __init__(self, interpreter: Path, folder: Path):
        env = {k: os.environ[k] for k in _PASS_ENV if k in os.environ}
        env["PYTHONUTF8"] = "1"
        # The libraries leave caches in the home folder: give them one of their own instead of the user's.
        home = folder / "home"
        home.mkdir(exist_ok=True)
        env.update(dict.fromkeys(("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"), str(home)))
        flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
        with open(folder / "worker.log", "wb") as log:
            self.proc = subprocess.Popen([str(interpreter), "-I", str(RUNTIME / "worker.py"), str(folder)],
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, env=env,
                                         cwd=str(folder), text=True, encoding="utf-8", bufsize=1, **flags)
        self.waiting: dict[int, queue.Queue] = {}
        self.lock = threading.Lock()
        self.ids = itertools.count(1)
        threading.Thread(target=self._read, name="market-desk-worker", daemon=True).start()

    def alive(self) -> bool:
        return self.proc.poll() is None

    def _read(self) -> None:
        for line in self.proc.stdout:
            try:
                reply = json.loads(line)
            except ValueError:
                continue
            if not isinstance(reply, dict):
                continue
            with self.lock:
                box = self.waiting.pop(reply.get("id"), None)
            if box:
                box.put(reply)
        self.proc.wait()
        with self.lock:
            left, self.waiting = list(self.waiting.values()), {}
        for box in left:
            box.put(None)

    def ask(self, op: str, args: dict, email: str, timeout: float):
        box: queue.Queue = queue.Queue(1)
        with self.lock:
            key = next(self.ids)
            self.waiting[key] = box
            try:
                self.proc.stdin.write(json.dumps({"id": key, "op": op, "args": args, "email": email}) + "\n")
                self.proc.stdin.flush()
            except (OSError, ValueError):
                self.waiting.pop(key, None)
                return None
        try:
            return box.get(timeout=timeout)
        except queue.Empty:
            with self.lock:
                self.waiting.pop(key, None)
            raise DeskError(f"No answer after {int(timeout)} seconds. The source may be slow; try again.") from None


_workers: dict[tuple, _Worker] = {}
_workers_lock = threading.Lock()


def _worker() -> _Worker:
    interpreter = python()
    if interpreter is None:
        raise DeskError(NOT_READY)
    key = (str(interpreter), str(data_dir()))
    with _workers_lock:
        worker = _workers.get(key)
        if worker is None or not worker.alive():
            worker = _workers[key] = _Worker(interpreter, Path(key[1]))
        return worker


def call(op: str, timeout: float = 150, **args):
    """Ask the worker. A worker that idled out or died between calls is started once more."""
    email = settings()["email"]
    reply = _worker().ask(op, args, email, timeout) or _worker().ask(op, args, email, timeout)
    if reply is None:
        raise DeskError(f"The data worker stopped. Its log is {data_dir() / 'worker.log'}.")
    if not reply["ok"]:
        raise DeskError(reply["error"])
    return reply["result"]


# ---- the user's own files --------------------------------------------------------------------------------------------


def add_file(path: str, cwd: str = "") -> dict:
    """CSV and Parquet become tables; documents become searchable passages, read by Hermes' own converter."""
    file = Path(path).expanduser()
    if not file.is_absolute():
        file = Path(cwd or os.getcwd()) / file
    file = file.resolve()
    kind = file.suffix.lower()
    if kind not in TABLE_FILES + TEXT_FILES:
        raise DeskError(f"Market Desk reads {', '.join(TABLE_FILES + TEXT_FILES)}, not {kind or 'this file'}.")
    if not file.is_file():
        raise DeskError(f"There is no file at {file}.")
    if file.stat().st_size > MAX_FILE:
        raise DeskError(f"{file.name} is over 50 MB.")
    digest = hashlib.sha256(file.read_bytes()).hexdigest()
    if kind in TABLE_FILES:
        return {"table": call("add_table", name=file.name, path=str(file), digest=digest)}
    if kind in (".md", ".txt"):
        text = file.read_text(encoding="utf-8", errors="replace")
    else:
        try:
            import anydoc
        except ImportError:
            raise DeskError("This Hermes install has no document reader. `hermes update` restores it.") from None
        try:
            text = anydoc.to_markdown(str(file))
        except Exception as exc:
            raise DeskError(f"{file.name} could not be read: {str(exc)[:200]}") from None
    return {"document": call("add_text", name=file.name, text=str(text or ""), digest=digest)}
