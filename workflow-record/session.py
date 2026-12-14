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
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from .recording import build_recording, is_secret_placeholder, recordings_dir, save_recording

SKILL_REF = "workflow-record:replay-recording"


class SessionError(RuntimeError):
    """A request the current state cannot take; ``code`` is a stable machine-readable reason."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def learn_line(path: Path) -> str:
    """The chat line that hands a saved recording to ``/learn`` (same wording as ``hermes record``)."""
    return f"/learn the browser workflow recorded in {path} (follow the {SKILL_REF} skill)"


def preview_steps(recording: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Recording steps for the preview, each with its index and whether its value is masked."""
    out = []
    for index, step in enumerate(recording.get("steps") or []):
        row = {k: v for k, v in step.items() if k != "t"}
        row["index"] = index
        row["masked"] = step.get("type") == "input" and is_secret_placeholder(step.get("value"))
        out.append(row)
    return out


def redact_steps(recording: Dict[str, Any], indices: Iterable[int]) -> Dict[str, Any]:
    """Copy of ``recording`` with the values of the chosen input steps replaced by placeholders.

    The user hides values the automatic masking could not know were private (an account
    number in a plain text field). Only ``input`` steps carry a value; other indices are ignored.
    """
    chosen = {int(i) for i in indices}
    steps = []
    for index, step in enumerate(recording.get("steps") or []):
        step = dict(step)
        if index in chosen and step.get("type") == "input" and not is_secret_placeholder(step.get("value")):
            name = step.get("selector", "").rsplit(" > ", 1)[-1] or "field"
            step["value"] = "{SECRET:" + f"hidden-{index + 1}:{name}" + "}"
        steps.append(step)
    return {**recording, "steps": steps}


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
                out["preview"] = {"url": self.preview["url"], "steps": preview_steps(self.preview)}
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

    def save(self, slug: str = "", redact: Iterable[int] = ()) -> Dict[str, Any]:
        """Write the previewed recording (with ``redact`` applied) and return its path + /learn line."""
        with self._lock:
            if self.state != "preview" or self.preview is None:
                raise SessionError("no_preview", "stop a recording before saving it")
            if not self.preview.get("steps"):
                raise SessionError("empty", "the recording has no steps; nothing to save")
            recording = redact_steps(self.preview, redact)
            path = save_recording(recording, slug or "recording", self._target_dir)
            self._reset()
        return {"path": str(path), "steps": len(recording["steps"]), "learn": learn_line(path)}


SESSION = TeachSession()
