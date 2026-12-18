"""One Desktop teaching session: start on a chosen tab, stop into a preview, then save or discard.

The Desktop half drives this through ``dashboard/plugin_api.py``. The states are::

    idle --start(tab)--> starting --> recording --stop--> stopping --> preview --save--> idle (file written)
            any of starting/recording/stopping/preview --discard--> idle (nothing written)

Each recording has an ``id``; every request that changes it must name that ``id``.

Nothing leaves the process while recording or previewing: the preview lives in memory, and
only ``save`` writes the recording file. Sending it to a model is a separate, later step the
user takes in a chat (``/learn``), so discarding the preview sends nothing anywhere.

One session per process, and one recorder per tab across processes: each profile's plugin host
is its own process with its own session, so ``start`` also takes an OS lock on the tab
(``target_lock``) that every process of the account sees. Two recorders on one tab would each
record the other's steps; recorders on different tabs never meet. The claim is released only
once the recorder thread has actually exited (stop, discard, save, a failed attach or the tab
closing), and dies with the process if it crashes.

A recording belongs to the profile that started it. One gateway can serve several profiles (a
request scoped to another profile's home), so every later request checks the profile it runs as:
another profile sees an idle page marked ``elsewhere`` (no tab, steps or preview) and is refused
``other_profile`` for start, stop, discard and save. The owner still finishes it, and the save
answer names that profile so the chat handoff goes to its agent.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import secrets
import threading
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from . import target_lock
from .sample import try_on_sample
from .recording import _SECRET_PARAM_RE, build_recording, is_secret_placeholder, recordings_dir, safe_slug, save_recording

SKILL_REF = "workflow-record:replay-recording"


def current_profile() -> Tuple[str, str]:
    """``(key, name)`` of the profile this request runs as: its home, compared the way core does,
    and the name the Desktop shows (``default`` for a home that is not ``.../profiles/<name>``)."""
    from hermes_constants import get_hermes_home

    home = Path(get_hermes_home())
    try:
        from hermes_constants import hermes_home_key
        key = hermes_home_key(home)
    except ImportError:  # older cores: the resolved path is the same identity
        key = str(home.expanduser().resolve(strict=False))
    name = home.name if home.parent.name == "profiles" and home.name else "default"
    return key, name


class SessionError(RuntimeError):
    """A request the current state cannot take; ``code`` is a stable machine-readable reason."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def learn_line(path: Path) -> str:
    """The chat line that hands a saved recording to ``/learn`` (same wording as ``hermes record``)."""
    return f"/learn the browser workflow recorded in {path} (follow the {SKILL_REF} skill)"


#: A URL inside a title (``Redirecting https://site/cb?code=x``), and a whole title that is a bare
#: ``host/path?query`` (a tab with no ``<title>`` reports its URL as the title).
_URL_IN_TEXT = re.compile(r"[a-z][a-z0-9+.-]*://\S+", re.IGNORECASE)
_BARE_URL = re.compile(r"^(?:[^\s/@:]+(?::[^\s/@]*)?@)?(?:[\w-]+\.)+[a-z]{2,}(?::\d+)?(?:[/?#]|$)", re.IGNORECASE)
#: Title words that can only be URL pieces: ``key=value`` (also ``key= value``, the value after
#: a space, and a glued ``=value``) and ``user:password@host``. A lone ``=`` between words
#: (``Q&A = help``) or a run of ``=`` (``== Bank ==``) is prose, not a piece.
_URL_PIECE = re.compile(r"(?<!\S)(?:[^\s=]\S*=\s*\S*|=+[^\s=]\S*)|[^\s/@]+:[^\s/@]*@\S*")
_PERCENT = re.compile(r"%[0-9a-f]{2}", re.IGNORECASE)


def _decoded(text: str) -> str:
    """``text`` with percent-encoding undone (repeatedly, for a doubly encoded title): a fully
    encoded URL (``https%3A%2F%2Fsite%2F%3Fcode%3Dx``) is still a URL, and its token must not
    survive as slug words (``https-3a-2f-2fsite-2f-3fcode-3dx``)."""
    for _ in range(4):
        if not _PERCENT.search(text):
            break
        text = urllib.parse.unquote(text)
    # A spaced assignment can be prose ("Q&A = help"). Only fold the space
    # before '=' for a recognized credential key, then use the normal URL rule.
    return re.sub(r"(?<!\S)([\w.-]+)\s+(?==)",
                  lambda m: m[1] if _SECRET_PARAM_RE.search(m[1]) else m[0], text)


def _host(url: str) -> str:
    url = _decoded(url or "")
    try:
        return urllib.parse.urlsplit(url if "://" in url else "//" + url).hostname or ""
    except ValueError:
        return ""


def is_url_shaped(title: str) -> bool:
    """Whether ``title`` is, or carries, a URL (whose query or user info may hold a token)."""
    text = _decoded((title or "").strip())
    return bool(_URL_IN_TEXT.search(text) or _BARE_URL.match(text) or _URL_PIECE.search(text))


def recording_name(title: str) -> str:
    """The file-name stem for a recording of a tab titled ``title``.

    A descriptive title keeps its words (``Bank - Ann Example`` -> ``bank-ann-example``). A URL in
    the title is reduced to its host, and ``key=value`` / ``user:password@`` pieces are dropped,
    so a token in a URL-shaped title never names the file or reaches the ``/learn`` line.
    """
    text = _decoded((title or "").strip())
    if not is_url_shaped(text):
        return safe_slug(text)
    if _BARE_URL.match(text) and not any(ch.isspace() for ch in text):
        return safe_slug(_host(text))
    text = _URL_IN_TEXT.sub(lambda m: " " + _host(m.group()) + " ", text)
    return safe_slug(_URL_PIECE.sub(" ", text))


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


def _css_char(ch: str) -> str:
    """Regex for one literal character as written, or CSS-escaped (``\\@``, ``\\40 ``), any case."""
    codes = sorted({ord(c) for c in (ch, ch.lower(), ch.upper()) if len(c) == 1})
    alts = [re.escape(ch), r"\\" + re.escape(ch)] + [r"\\0*%x[ \t\n]?" % code for code in codes]
    return "(?:" + "|".join(alts) + ")"


def _occurrences(secret: str) -> "re.Pattern[str]":
    """``secret`` as typed, or with any characters percent-encoded (``+`` for a space, ``%25``
    for a doubly encoded ``%``) or CSS-escaped (``\\@``, ``\\.``, ``\\31 ``: how the recorder
    writes an id or attribute value into a selector, so ``button#ann\\@x\\.com`` hides with
    ``ann@x.com``), or both at once (``ann\\%40x``: a percent-encoded value in a selector, its
    ``%`` CSS-escaped), any case."""
    percent = "(?:" + _css_char("%") + "(?:25)?)"
    parts = []
    for ch in secret:
        alts = [_css_char(ch), "".join(percent + _css_char(h1) + _css_char(h2)
                                       for h1, h2 in (f"{b:02x}" for b in ch.encode("utf-8")))]
        if ch == " ":
            alts.append(_css_char("+"))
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
            # The recorder's own placeholders are opaque for the same reason (recording.py).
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


def _fingerprint(doc: Dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(doc, sort_keys=True, default=str).encode("utf-8")).hexdigest()


class TeachSession:
    """The recorder state machine behind the Desktop Teach page (thread-safe).

    Every recording gets a fresh ``id`` and every transition bumps ``rev``. ``start`` and ``stop``
    wait for the browser with the lock released, so each re-checks on wake that its recording is
    still the current one: a ``discard`` (or a discard plus a new ``start``) landing in that wait
    wins, and the late step undoes only its own recorder instead of reviving or overwriting the
    newer state. ``stop``/``discard``/``save`` must name the recording they act on, so a window
    still showing an older recording cannot stop, drop or save the one that replaced it.
    """

    def __init__(self, profile: Any = None, lock_dir: Optional[Path] = None) -> None:
        #: Who is asking (``current_profile``); injectable for tests.
        self._profile = profile or current_profile
        #: Where tab claims live (``target_lock.default_lock_dir`` when None, read at each start).
        self._lock_dir = lock_dir
        self._lock = threading.Lock()
        #: Per-process token: a client that sees it change knows ``rev`` restarted from zero.
        self.instance = secrets.token_hex(8)
        self.rev = 0
        self._reset()

    def _reset(self) -> None:
        self.rev += 1
        self.id = ""
        self.state = "idle"
        self.tab: Dict[str, str] = {}
        self.started_at = ""
        self.events: List[Dict[str, Any]] = []
        self.preview: Optional[Dict[str, Any]] = None
        #: The last Try-on-sample result for this preview, with the fingerprint of the exact
        #: document it checked (``_fingerprint``): a save with other Hide choices is not verified.
        self.sample_result: Optional[Dict[str, Any]] = None
        self.error = ""
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._live: Dict[str, Any] = {}
        self._target_dir: Optional[Path] = None
        self._owner: Tuple[str, str] = ("", "")

    def _foreign(self) -> bool:
        """True when a recording is held and the asking profile is not the one that started it."""
        if not self.id:
            return False
        asking = self._profile()
        if not self._owner[0]:  # state built without ``start`` (tests): the first asker owns it
            self._owner = asking
        return asking[0] != self._owner[0]

    def _refuse_foreign(self) -> None:
        # Names nothing of the owner's: not its profile, tab or recording.
        if self._foreign():
            raise SessionError("other_profile", "another profile is using the recorder; switch to it to stop or save")

    def _set_state(self, state: str) -> None:
        self.state = state
        self.rev += 1

    def _claim(self, recording: str, states: Tuple[str, ...], code: str, message: str) -> None:
        """Refuse unless ``recording`` names the current recording and it is in one of ``states``."""
        if self.id and recording != self.id:
            raise SessionError("stale", "that recording was replaced; the Teach page shows the current one")
        if self.state not in states:
            raise SessionError(code, message)

    def status(self) -> Dict[str, Any]:
        with self._lock:
            return self._status_locked()

    def _status_locked(self) -> Dict[str, Any]:
        if self._foreign():
            return {"id": "", "rev": self.rev, "instance": self.instance, "state": "idle", "tab": {},
                    "started_at": "", "events": 0, "error": "", "elsewhere": True}
        out: Dict[str, Any] = {"profile": self._owner[1], "elsewhere": False,"id": self.id, "rev": self.rev, "instance": self.instance,
                               "state": self.state, "tab": dict(self.tab), "started_at": self.started_at,
                               "events": len(self.events), "error": self.error}
        if self.state == "recording" and self._thread is not None and not self._thread.is_alive():
            out["error"] = self.error or "the recorder stopped (the tab or browser closed)"
        if self.preview is not None:
            # Everything the saved file holds, plus the file name the save will use.
            out["preview"] = {**{k: v for k, v in self.preview.items() if k != "steps"},
                              "name": recording_name(self.tab.get("title", "")),
                              "steps": preview_steps(self.preview)}
            if self.sample_result is not None:
                out["preview"]["sample"] = {k: v for k, v in self.sample_result.items() if k != "fingerprint"}
        return out

    def start(self, ws_url: str, target_id: str, record: Any, timeout: float = 20.0) -> Dict[str, Any]:
        """Attach ``record`` (``cdp.record_over_cdp``) to ``target_id`` and wait until it is live."""
        with self._lock:
            self._refuse_foreign()
            if self.state != "idle":
                raise SessionError("busy", f"a recording is already {self.state}; stop or discard it first")
            try:
                claim = target_lock.TargetLock.acquire(ws_url, target_id, self._lock_dir)
            except target_lock.TargetBusy:
                # Names nothing of the holder's: not its profile, process or recording.
                raise SessionError("tab_busy", "that tab is already being recorded (another profile or "
                                   "window); stop it there or pick another tab") from None
            except OSError as exc:
                raise SessionError("lock_failed", "could not claim the tab for recording "
                                   f"({exc.__class__.__name__})") from None
            self._reset()
            mine = self.id = secrets.token_hex(8)
            self._owner = self._profile()  # bound for the recording's whole life
            self._set_state("starting")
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
                        if self.id == mine:  # never blame a later recording for this one's end
                            self.error = str(exc) or exc.__class__.__name__
                            self.rev += 1
                finally:
                    # The recorder has really let go of the tab: only now may another one attach.
                    claim.release()

            self._thread = threading.Thread(target=runner, name="workflow-record-teach", daemon=True)
            try:
                self._thread.start()
            except BaseException:
                claim.release()
                self._reset()
                raise
        deadline = time.monotonic() + timeout
        while not (live["ready"] or errors or stop.is_set()) and time.monotonic() < deadline:
            time.sleep(0.05)
        with self._lock:
            if self.id != mine or self.state != "starting":
                stop.set()  # discarded while attaching: end this recorder, leave the newer state alone
                raise SessionError("discarded", "the recording was discarded while it was starting")
            if not live["ready"]:
                reason = str(errors[0]) if errors else "timed out attaching to the tab"
                stop.set()
                self._reset()
                raise SessionError("attach_failed", reason)
            self.tab = {"id": target_id, "title": str(live.get("title") or ""), "url": str(live.get("url") or "")}
            self._set_state("recording")
        return self.status()

    def stop(self, recording: str) -> Dict[str, Any]:
        """Stop recording ``recording`` and hold the normalized (masked) recording as an in-memory preview."""
        with self._lock:
            self._refuse_foreign()
            self._claim(recording, ("recording",), "not_recording", "nothing is being recorded")
            self._set_state("stopping")
            thread, events, url, started_at = self._thread, self.events, self.tab.get("url", ""), self.started_at
            self._stop.set()
        if thread is not None:
            thread.join(timeout=5)
        try:
            preview: Optional[Dict[str, Any]] = build_recording(url, started_at, list(events))
            failure = ""
        except Exception as exc:  # noqa: BLE001 - any captured event the normalizer chokes on
            # Never leave the recording stuck in "stopping", and never echo the exception: its text
            # can quote a captured URL or value. The recorder is already ended; drop what it held.
            preview, failure = None, exc.__class__.__name__
        with self._lock:
            if self.id != recording or self.state != "stopping":
                raise SessionError("discarded", "the recording was discarded while it was stopping")
            if preview is None:
                self._reset()
                self.error = f"the recording could not be prepared ({failure}); nothing was saved"
                raise SessionError("stop_failed", self.error)
            self.preview = preview
            self._set_state("preview")
        return self.status()

    def discard(self, recording: str) -> Dict[str, Any]:
        """Drop ``recording`` (starting, recording, stopping or previewed). Writes and sends nothing."""
        with self._lock:
            if not self.id:
                return self._status_locked()  # nothing held: already what discard asks for
            self._refuse_foreign()
            self._claim(recording, ("starting", "recording", "stopping", "preview"), "busy", "")
            thread, stop = self._thread, self._stop
            stop.set()
            self._reset()  # a new id/rev at once: a start or stop waking up later sees it lost
        if thread is not None:
            thread.join(timeout=5)
        return self.status()

    def _redacted_locked(self, slug: str, redact: Iterable[int], hide: Iterable[str]) -> Tuple[Dict[str, Any], str]:
        """The document and file-name stem ``save`` writes for these choices. ``review`` returns the
        very same pair, so the review screen shows exactly what the file will hold."""
        hide = list(hide)
        recording_doc, hidden = redact_recording(self.preview or {}, redact, [k for k in hide if k != "name"])
        # Never trust the slug as sent: an older client may send the raw (URL-shaped) tab title.
        stem = recording_name(slug)
        # The file name lands in the /learn line too, so a hidden text never names the file:
        # neither the text itself nor, for a hidden URL, its host (a URL-shaped title's name).
        hid_url = any(k == "url" or str(k).endswith(".url") for k in hide)
        if "name" in hide or any(
                safe_slug(text) in stem or (is_url_shaped(text) and _host(text)
                                            and safe_slug(_host(text)) in stem)
                for text in hidden if len(text) >= MIN_SCRUB_LEN) or (
                hid_url and (is_url_shaped(self.tab.get("title", "")) or is_url_shaped(slug))):
            stem = "recording"
        return recording_doc, stem

    def review(self, recording: str, slug: str = "", redact: Iterable[int] = (),
               hide: Iterable[str] = ()) -> Dict[str, Any]:
        """The preview as ``save`` would write it with these Hide choices: every URL, selector, label
        and the file name passed through the saver's own scrubber. Changes and writes nothing."""
        with self._lock:
            self._refuse_foreign()
            self._claim(recording, ("preview",), "no_preview", "stop a recording before reviewing it")
            doc, stem = self._redacted_locked(slug, redact, hide)
            return {"id": self.id, "rev": self.rev,
                    "preview": {**{k: v for k, v in doc.items() if k != "steps"}, "name": stem,
                                "steps": preview_steps(doc)}}

    def sample(self, recording: str, slug: str = "", redact: Iterable[int] = (), hide: Iterable[str] = (),
               sample: str = "", expect: str = "") -> Dict[str, Any]:
        """Try previewed ``recording``, as ``save`` would write it with these Hide choices, on the
        read-only ``sample`` page (``sample.try_on_sample``) against the user's ``expect`` check.
        Loads, clicks, types and submits nothing; writes nothing. The verdict is kept for ``save``."""
        with self._lock:
            self._refuse_foreign()
            self._claim(recording, ("preview",), "no_preview", "stop a recording before trying it")
            doc, _stem = self._redacted_locked(slug, redact, hide)
        result = try_on_sample(doc, sample, expect)
        with self._lock:
            if self.id != recording or self.state != "preview":
                raise SessionError("stale", "that recording was replaced; the Teach page shows the current one")
            self.sample_result = {**result, "fingerprint": _fingerprint(doc)}
            self.rev += 1
            return {"id": self.id, "rev": self.rev, **result}

    def save(self, recording: str, slug: str = "", redact: Iterable[int] = (),
             hide: Iterable[str] = ()) -> Dict[str, Any]:
        """Write previewed ``recording`` with ``redact``/``hide`` applied (``redact_recording``;
        ``hide`` may also name ``"name"``: the file is then called ``recording-<time>``) and
        return its path + /learn line."""
        with self._lock:
            self._refuse_foreign()
            self._claim(recording, ("preview",), "no_preview", "stop a recording before saving it")
            if not self.preview or not self.preview.get("steps"):
                raise SessionError("empty", "the recording has no steps; nothing to save")
            recording_doc, stem = self._redacted_locked(slug, redact, hide)
            tried = self.sample_result
            if tried is not None:
                # Verified only if the file written is the very document that passed the sample.
                counts = tried["counts"]
                recording_doc = {**recording_doc, "sample_check": {
                    "verified": bool(tried["verified"]) and tried["fingerprint"] == _fingerprint(recording_doc),
                    **counts, "check_passed": bool(tried["check"]["passed"])}}
            path = save_recording(recording_doc, stem, self._target_dir)
            owner = self._owner[1]
            self._reset()
        return {"path": str(path), "steps": len(recording_doc["steps"]), "learn": learn_line(path), "profile": owner}


SESSION = TeachSession()
