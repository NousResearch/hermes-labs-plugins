"""One Desktop teaching session: start on a chosen tab, stop into a preview, then save or discard.

The Desktop half drives this through ``dashboard/plugin_api.py``. The states are::

    idle --start(tab)--> recording --stop--> preview --save--> idle (file written)
                                                  \\--discard--> idle (nothing written)

Nothing leaves the process while recording or previewing: the preview lives in memory, and
only ``save`` writes the recording file. Sending it to a model is a separate, later step the
user takes in a chat (``/learn``), so discarding the preview sends nothing anywhere.

One session per process: a gateway serves one person's browser, and two recorders on one
browser would interleave their steps.
"""

from __future__ import annotations

import asyncio
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .recording import build_recording, is_secret_placeholder, recordings_dir, safe_slug, save_recording

SKILL_REF = "workflow-record:replay-recording"


class SessionError(RuntimeError):
    """A request the current state cannot take; ``code`` is a stable machine-readable reason."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def learn_line(path: Path) -> str:
    """The chat line that hands a saved recording to ``/learn`` (same wording as ``hermes record``)."""
    return f"/learn the browser workflow recorded in {path} (follow the {SKILL_REF} skill)"


#: Step fields besides an input's value that the preview lets the user hide.
HIDEABLE_FIELDS = ("url", "selector", "text")
#: Hidden text shorter than this is replaced only in its own field: scrubbing one or two
#: characters out of every URL and selector would wreck the recording without hiding anything.
MIN_SCRUB_LEN = 3


def preview_steps(recording: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Every saved step field for the preview, plus its index and whether its value is masked."""
    out = []
    for index, step in enumerate(recording.get("steps") or []):
        row = dict(step)
        row["index"] = index
        row["masked"] = step.get("type") == "input" and is_secret_placeholder(step.get("value"))
        out.append(row)
    return out


def _occurrences(secret: str) -> "re.Pattern[str]":
    """``secret`` as typed, or with any characters percent-encoded (``+`` for a space), any case."""
    parts = []
    for ch in secret:
        alts = [re.escape(ch), "".join(f"%{b:02x}" for b in ch.encode("utf-8"))]
        if ch == " ":
            alts.append(r"\+")
        parts.append("(?:" + "|".join(alts) + ")")
    return re.compile("".join(parts), re.IGNORECASE)


def _scrub(value: Any, patterns: List[Any]) -> Any:
    if not isinstance(value, str) or is_secret_placeholder(value):
        return value
    for pattern, placeholder in patterns:
        value = pattern.sub(lambda _m, p=placeholder: p, value)
    return value


def redact_recording(recording: Dict[str, Any], indices: Iterable[int] = (),
                     hide: Iterable[str] = ()) -> Tuple[Dict[str, Any], List[str]]:
    """Copy of ``recording`` with what the user hid replaced by ``{SECRET:hidden-...}`` placeholders,
    plus the hidden texts themselves (so the caller can keep them out of the file name too).

    ``indices`` picks input steps whose typed value is hidden (an account number in a plain
    field). ``hide`` names other fields: ``"url"`` (the starting URL) or ``"<index>.<field>"``
    for a step's ``url``/``selector``/``text``. Every hidden text is then scrubbed from EVERY
    saved string as well, percent-encoded forms included, because the same account usually
    comes back later in the task (the next page's URL, a link selector, a button label).
    Unknown ``hide`` keys refuse rather than leave the user believing something was hidden.
    """
    steps = [dict(step) for step in recording.get("steps") or []]
    rec = {**recording, "steps": steps}
    hidden: List[tuple] = []

    def take(holder: Dict[str, Any], key: str, placeholder: str) -> None:
        old = holder.get(key)
        if isinstance(old, str) and old and not is_secret_placeholder(old):
            holder[key] = placeholder
            hidden.append((old, placeholder))

    for index in sorted({int(i) for i in indices}):
        if 0 <= index < len(steps) and steps[index].get("type") == "input":
            # Never name the field after its selector: placeholders are not scrubbed, so a selector
            # the user also hid (an id carrying their email) would survive inside the placeholder.
            take(steps[index], "value", "{SECRET:" + f"hidden-{index + 1}:value" + "}")
    for key in hide:
        if key == "url":
            take(rec, "url", "{SECRET:hidden-start-url}")
            continue
        index_text, _, field = str(key).partition(".")
        if not index_text.isdigit() or field not in HIDEABLE_FIELDS or int(index_text) >= len(steps):
            raise SessionError("bad_hide", f"cannot hide {key!r}: not a field of this recording")
        index = int(index_text)
        take(steps[index], field, "{SECRET:" + f"hidden-{index + 1}:{field}" + "}")

    patterns = [(_occurrences(old), placeholder) for old, placeholder in
                sorted(hidden, key=lambda pair: -len(pair[0])) if len(old) >= MIN_SCRUB_LEN]
    if patterns:
        rec["url"] = _scrub(rec.get("url"), patterns)
        for step in steps:
            for field in ("url", "selector", "text", "value"):
                if field in step:
                    step[field] = _scrub(step[field], patterns)
    return rec, [old for old, _ in hidden]


class TeachSession:
    """The recorder state machine behind the Desktop Teach page (thread-safe)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._reset()

    def _reset(self) -> None:
        self.state = "idle"
        self.tab: Dict[str, str] = {}
        self.started_at = ""
        self.events: List[Dict[str, Any]] = []
        self.preview: Optional[Dict[str, Any]] = None
        self.error = ""
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._live: Dict[str, Any] = {}
        self._target_dir: Optional[Path] = None

    def status(self) -> Dict[str, Any]:
        with self._lock:
            out: Dict[str, Any] = {"state": self.state, "tab": dict(self.tab), "started_at": self.started_at,
                                   "events": len(self.events), "error": self.error}
            if self.state == "recording" and self._thread is not None and not self._thread.is_alive():
                out["error"] = self.error or "the recorder stopped (the tab or browser closed)"
            if self.preview is not None:
                # Everything the saved file holds, plus the file name the save will use.
                out["preview"] = {**{k: v for k, v in self.preview.items() if k != "steps"},
                                  "name": safe_slug(self.tab.get("title", "")),
                                  "steps": preview_steps(self.preview)}
            return out

    def start(self, ws_url: str, target_id: str, record: Any, timeout: float = 20.0) -> Dict[str, Any]:
        """Attach ``record`` (``cdp.record_over_cdp``) to ``target_id`` and wait until it is live."""
        with self._lock:
            if self.state != "idle":
                raise SessionError("busy", f"a recording is already {self.state}; stop or discard it first")
            self._reset()
            self.state = "starting"
            # Resolved now, inside the request that started it: the profile that asked owns the file.
            self._target_dir = recordings_dir()
            self.started_at = datetime.now(timezone.utc).isoformat()
            live = self._live = {"url": "", "title": "", "ready": False}
            events, stop = self.events, self._stop
            errors: List[BaseException] = []

            def runner() -> None:
                try:
                    asyncio.run(record(ws_url, events, stop, live, target_id))
                except BaseException as exc:  # noqa: BLE001 - reported through status()
                    errors.append(exc)
                    with self._lock:
                        self.error = str(exc) or exc.__class__.__name__

            self._thread = threading.Thread(target=runner, name="workflow-record-teach", daemon=True)
            self._thread.start()
        deadline = time.monotonic() + timeout
        while not (live["ready"] or errors) and time.monotonic() < deadline:
            time.sleep(0.05)
        with self._lock:
            if not live["ready"]:
                reason = str(errors[0]) if errors else "timed out attaching to the tab"
                self._stop.set()
                self._reset()
                raise SessionError("attach_failed", reason)
            self.state = "recording"
            self.tab = {"id": target_id, "title": str(live.get("title") or ""), "url": str(live.get("url") or "")}
        return self.status()

    def stop(self) -> Dict[str, Any]:
        """Stop recording and hold the normalized (masked) recording as an in-memory preview."""
        with self._lock:
            if self.state != "recording":
                raise SessionError("not_recording", "nothing is being recorded")
            thread = self._thread
            self._stop.set()
        if thread is not None:
            thread.join(timeout=5)
        with self._lock:
            self.preview = build_recording(self.tab.get("url", ""), self.started_at, list(self.events))
            self.state = "preview"
        return self.status()

    def discard(self) -> Dict[str, Any]:
        """Drop whatever is held (a running recorder or a preview). Writes and sends nothing."""
        with self._lock:
            thread = self._thread
            self._stop.set()
        if thread is not None:
            thread.join(timeout=5)
        with self._lock:
            self._reset()
        return self.status()

    def save(self, slug: str = "", redact: Iterable[int] = (), hide: Iterable[str] = ()) -> Dict[str, Any]:
        """Write the previewed recording with ``redact``/``hide`` applied (``redact_recording``;
        ``hide`` may also name ``"name"``: the file is then called ``recording-<time>``) and
        return its path + /learn line."""
        hide = list(hide)
        with self._lock:
            if self.state != "preview" or self.preview is None:
                raise SessionError("no_preview", "stop a recording before saving it")
            if not self.preview.get("steps"):
                raise SessionError("empty", "the recording has no steps; nothing to save")
            recording, hidden = redact_recording(self.preview, redact, [k for k in hide if k != "name"])
            stem = safe_slug(slug)
            # The file name lands in the /learn line too, so a hidden text never names the file.
            if "name" in hide or any(safe_slug(text) in stem for text in hidden if len(text) >= MIN_SCRUB_LEN):
                stem = "recording"
            path = save_recording(recording, stem, self._target_dir)
            self._reset()
        return {"path": str(path), "steps": len(recording["steps"]), "learn": learn_line(path)}


SESSION = TeachSession()
