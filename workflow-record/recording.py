"""Recording model: the in-page recorder, secret masking, normalization, save/list.

Everything here except ``save_recording`` / ``list_recordings`` is a pure function of its
inputs. The CDP transport lives in ``cdp.py`` and the ``hermes record`` command in ``cli.py``.

Recording JSON (``RECORDING_VERSION``)::

    {
      "version": 1,
      "started_at": "2026-10-21T12:00:00+00:00",
      "url": "https://example.com/start",
      "steps": [
        {"t": 0.0, "type": "click", "selector": "#login > button", "text": "Sign in"},
        {"t": 1.2, "type": "input", "selector": "input[name=\\"user\\"]", "value": "alice"},
        {"t": 2.0, "type": "input", "selector": "input[name=\\"pw\\"]", "value": "{SECRET:password-1}"},
        {"t": 2.5, "type": "enter", "selector": "input[name=\\"pw\\"]"},
        {"t": 3.1, "type": "navigate", "url": "https://example.com/home"}
      ]
    }

``t`` is seconds since the first step. Step types: ``click``, ``input`` (final value on
``change``, not per keystroke), ``enter``, ``navigate`` (top frame) and ``manual``
(``hermes record --manual`` narration).

Secrets are masked twice. The recorder JS never reads the value of a password or
secret-autocomplete field: it ships a ``{SECRET:<kind>}`` placeholder (``password`` or the
secret ``autocomplete`` token), so the value never crosses the CDP socket. ``normalize_event``
masks again from the field type and autocomplete hint the recorder reports, so a page that swaps
an input's type mid-flight, or a hand-made event, still cannot put a raw password on disk.

Placeholders are opaque: ``build_recording`` relabels every masked value as
``{SECRET:<kind>-<n>}``, numbered per distinct field (selector), so the same field typed twice
keeps one label and replay binds it through the step's ``selector``. Labels never come from the
page's ids, names or labels, which can carry the user's email or account (``id="pin-ann@x"``),
and placeholders are never scrubbed by the Teach preview's "hide". A placeholder sent by an older
recorder still installed in a tab (``{SECRET:<id>}``) is relabelled the same way.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

RECORDING_VERSION = 1

# Anything else arriving over the binding is dropped (forward-compat with newer recorder JS).
KNOWN_EVENT_TYPES = ("click", "input", "enter", "navigate", "manual")

SECRET_INPUT_TYPES = ("password",)
SECRET_AUTOCOMPLETE = ("current-password", "new-password", "one-time-code", "cc-number", "cc-csc")

# ``autocomplete`` is a SPACE-SEPARATED token list in HTML, so a field that names a secret among
# other tokens ("username current-password", "section-login one-time-code") is a secret field too.
# Comparing the whole attribute string missed those: the recorder read the value, it crossed the
# CDP socket, and the second masking pass missed it too, so the plaintext secret landed in the
# recording file. One pattern for both sides - the recorder JS and the Python pass agree by
# construction and cannot drift apart.
_SECRET_AUTOCOMPLETE_RE = re.compile(
    # ``\-`` is an identity escape in Python but not in a strict JS RegExp, so the dash stays plain.
    r"(?:^|\s)(?:%s)(?:\s|$)" % "|".join(
        re.escape(token).replace(r"\-", "-") for token in SECRET_AUTOCOMPLETE),
    re.IGNORECASE,
)

BINDING_NAME = "__hermesRecord"

# The raw buffer is append-only until Ctrl-C and is only read at save time, so a long
# demonstration on a busy page (or a page firing changes on scroll) grew it without bound.
# Cap it and drop the OLDEST: the tail is what the user just did, and the earliest steps
# are the ones worth losing.
MAX_RAW_EVENTS = 10_000

_SECRET_PLACEHOLDER_RE = re.compile(r"^\{SECRET:[^{}]*\}$")

# URL parameters that carry a credential by name. A password field in a GET form, or an
# OAuth/magic-link redirect (``?code=``, ``#access_token=``), puts the secret in the NEXT page's
# URL, where the field masking above never sees it.
# Whole-name matches for short generic words (so ``zip_code`` or ``monkey`` stay), substring
# matches for words that only ever name a credential (``access_token``, ``client_secret``).
_SECRET_PARAM_RE = re.compile(
    r"^(?:code|key|auth|sig|signature|sid|otp|pwd|pass|pin|cvc|cvv|csc|ssn|session|sessionid)$"
    r"|password|passwd|passcode|secret|token|api[_-]?key",
    re.IGNORECASE,
)

# Injected with Page.addScriptToEvaluateOnNewDocument (survives navigations) and
# Runtime.evaluate (the page already loaded). Events go to Python through the
# Runtime.addBinding channel. Navigations are observed CDP-side (Page.frameNavigated).
RECORDER_JS = r"""
(() => {
  if (window.__hermesRecorderInstalled) return;
  window.__hermesRecorderInstalled = true;

  const SECRET_TYPES = %(secret_types)s;
  const SECRET_AUTOCOMPLETE = new RegExp(%(secret_autocomplete_pattern)s, "i");
  const BINDING = %(binding)s;

  const send = (ev) => {
    try {
      if (typeof window[BINDING] === "function") window[BINDING](JSON.stringify(ev));
    } catch (e) { /* the recorder must never break the page */ }
  };

  // Attribute *values* need escaping too: a value containing `"` closes the selector string
  // early and every click/input on that element records a selector that never matches on
  // replay. The id branch is already safe through CSS.escape(); this covers the attribute
  // hooks it falls back to.
  const cssAttr = (v) => String(v).replace(/\\/g, "\\\\").replace(/"/g, '\\"');

  // CSS path: id, else a stable attribute hook, else nth-of-type up to the nearest id/body.
  const cssPath = (el) => {
    if (!(el instanceof Element)) return "";
    const parts = [];
    while (el && el.nodeType === Node.ELEMENT_NODE) {
      let part = el.nodeName.toLowerCase();
      if (el.id) {
        parts.unshift(part + "#" + CSS.escape(el.id));
        break;
      }
      const name = el.getAttribute("name");
      const testId = el.getAttribute("data-testid") || el.getAttribute("data-test-id");
      const aria = el.getAttribute("aria-label");
      if (testId) part += `[data-testid="${cssAttr(testId)}"]`;
      else if (name) part += `[name="${cssAttr(name)}"]`;
      else if (aria) part += `[aria-label="${cssAttr(aria)}"]`;
      else {
        let sib = el, nth = 1;
        while ((sib = sib.previousElementSibling)) {
          if (sib.nodeName === el.nodeName) nth++;
        }
        if (nth > 1 || el.nextElementSibling) part += `:nth-of-type(${nth})`;
      }
      parts.unshift(part);
      el = el.parentElement;
    }
    return parts.join(" > ");
  };

  const lower = (v) => String(v || "").toLowerCase();
  const autocompleteOf = (el) => lower(el.getAttribute && el.getAttribute("autocomplete"));
  const isSecretField = (el) =>
    SECRET_TYPES.includes(lower(el.type)) || SECRET_AUTOCOMPLETE.test(autocompleteOf(el));
  // Opaque: what KIND of secret, never which element. An id, label or placeholder can carry
  // the user's email or account number, and the placeholder is never scrubbed later.
  const secretKind = (el) => {
    if (SECRET_TYPES.includes(lower(el.type))) return lower(el.type);
    const tokens = autocompleteOf(el).split(/\s+/);
    return tokens.find((t) => SECRET_AUTOCOMPLETE.test(t)) || "secret";
  };

  // Visible label of a clicked element. Field values are never read here: a click on a
  // filled text or password field would otherwise copy what was typed into the step.
  const BUTTON_TYPES = ["button", "submit", "reset"];
  const clickText = (el) => {
    const tag = el.nodeName.toLowerCase();
    // A rich-text editor's innerText is what the user typed into it.
    if (el.isContentEditable) return "";
    if (tag === "input") return BUTTON_TYPES.includes(lower(el.type)) ? String(el.value || "") : "";
    if (tag === "textarea" || tag === "select") return "";
    return String(el.innerText || "");
  };

  document.addEventListener("click", (e) => {
    const el = e.target instanceof Element ? e.target : null;
    if (!el) return;
    send({
      t: Date.now(),
      type: "click",
      selector: cssPath(el),
      tag: el.nodeName.toLowerCase(),
      editable: !!el.isContentEditable,
      inputType: lower(el.type),
      autocomplete: autocompleteOf(el),
      text: clickText(el).trim().slice(0, 120),
    });
  }, true);

  // Final value on change, not per keystroke. Secret fields are masked HERE: their value is never read.
  document.addEventListener("change", (e) => {
    const el = e.target;
    if (!el || typeof el.value === "undefined") return;
    const secret = isSecretField(el);
    send({
      t: Date.now(),
      type: "input",
      selector: cssPath(el),
      tag: lower(el.nodeName),
      inputType: lower(el.type),
      autocomplete: autocompleteOf(el),
      // The form-submission name only: what a GET form puts in the next URL (see mask_url).
      name: String(el.name || ""),
      value: secret ? "{SECRET:" + secretKind(el) + "}" : String(el.value).slice(0, 500),
    });
  }, true);

  document.addEventListener("keydown", (e) => {
    if (e.key !== "Enter") return;
    const el = e.target instanceof Element ? e.target : null;
    send({ t: Date.now(), type: "enter", selector: el ? cssPath(el) : "" });
  }, true);
})();
""" % {
    "secret_types": json.dumps(list(SECRET_INPUT_TYPES)),
    "secret_autocomplete_pattern": json.dumps(_SECRET_AUTOCOMPLETE_RE.pattern),
    "binding": json.dumps(BINDING_NAME),
}


def is_secret_placeholder(value: Any) -> bool:
    """True when ``value`` is already a ``{SECRET:name}`` placeholder."""
    return isinstance(value, str) and bool(_SECRET_PLACEHOLDER_RE.match(value))


def is_secret_field(input_type: str = "", autocomplete: str = "") -> bool:
    """Whether this field holds a secret: a secret input type, or a secret ``autocomplete`` token.

    ``autocomplete`` is a token list, so a field that names a secret among other tokens
    ("username current-password") is one too.
    """
    return (input_type or "").strip().lower() in SECRET_INPUT_TYPES or bool(
        _SECRET_AUTOCOMPLETE_RE.search(autocomplete or ""))


def secret_kind(input_type: str = "", autocomplete: str = "") -> str:
    """What kind of secret a field holds: ``password``, its secret ``autocomplete`` token, else ``secret``."""
    kind = (input_type or "").strip().lower()
    if kind in SECRET_INPUT_TYPES:
        return kind
    for token in (autocomplete or "").lower().split():
        if token in SECRET_AUTOCOMPLETE:
            return token
    return "secret"


def mask_value(value: Any, input_type: str = "", autocomplete: str = "", name: str = "") -> str:
    """Storable form of an input value: a secret field's value (or any placeholder) becomes
    ``{SECRET:<kind>}``. ``name`` is accepted for older callers and ignored: a label taken from
    the page can name the user (an id carrying their email), so it never goes into a placeholder.
    """
    del name
    text = "" if value is None else str(value)
    if is_secret_placeholder(text) or is_secret_field(input_type, autocomplete):
        return "{SECRET:" + secret_kind(input_type, autocomplete) + "}"
    return text


def selector_for(event: Dict[str, Any]) -> str:
    """Selector with fallbacks: explicit selector, then tag (+ text hint), then ``*``; never ''."""
    selector = str(event.get("selector") or "").strip()
    if selector:
        return selector
    tag = str(event.get("tag") or "").strip().lower()
    text = str(event.get("text") or "").strip()
    if tag and text:
        return f"{tag}:contains({text[:40]!r})"
    return tag or "*"


_BUTTON_INPUT_TYPES = ("button", "submit", "reset")


def _is_field_click(raw: Dict[str, Any], input_type: str, autocomplete: str) -> bool:
    """A click on a form field, whose "text" could only be what was typed into it."""
    if raw.get("editable"):
        return True
    tag = str(raw.get("tag") or "").strip().lower()
    if tag in ("textarea", "select"):
        return True
    if tag == "input" and input_type.strip().lower() not in _BUTTON_INPUT_TYPES:
        return True
    return is_secret_field(input_type, autocomplete)


def normalize_event(raw: Any) -> Optional[Dict[str, Any]]:
    """One recorder/CDP event as a recording step, or None to drop it."""
    if not isinstance(raw, dict):
        return None
    etype = str(raw.get("type") or "").strip().lower()
    if etype not in KNOWN_EVENT_TYPES:
        return None
    try:
        t = float(raw.get("t") or 0.0)
    except (TypeError, ValueError):
        t = 0.0
    step: Dict[str, Any] = {"t": t, "type": etype}

    if etype in ("navigate", "manual"):
        key = "url" if etype == "navigate" else "text"
        value = str(raw.get(key) or "").strip()
        if not value:
            return None
        step[key] = value
        return step

    step["selector"] = selector_for(raw)
    input_type = str(raw.get("inputType") or "")
    autocomplete = str(raw.get("autocomplete") or "")
    if etype == "click":
        text = str(raw.get("text") or "").strip()
        if text and not _is_field_click(raw, input_type, autocomplete):
            step["text"] = text
    elif etype == "input":
        step["value"] = mask_value(raw.get("value"), input_type, autocomplete, str(raw.get("name") or ""))
    return step


def build_recording(url: str, started_at: str, events: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Normalize, order by capture time, and rebase ``t`` so the first step is 0.0 s.

    Epoch-millisecond inputs (what the recorder ships) become relative seconds; small
    already-relative values (manual steps) pass through. Every URL (start and navigations) goes
    through ``mask_url`` with the names of the secret fields this recording saw.
    """
    steps = [s for s in (normalize_event(e) for e in events) if s is not None]
    steps.sort(key=lambda s: s["t"])
    _number_placeholders(steps)
    if steps:
        base = steps[0]["t"]
        for s in steps:
            rel = s["t"] - base
            s["t"] = round(rel / 1000.0, 3) if base > 1e10 else round(rel, 3)
    secret_names = {str(e.get("name") or "") for e in events if isinstance(e, dict)
                    and str(e.get("type") or "").lower() == "input"
                    and (is_secret_placeholder(e.get("value"))
                         or is_secret_field(str(e.get("inputType") or ""), str(e.get("autocomplete") or "")))}
    for s in steps:
        if s["type"] == "navigate":
            s["url"] = mask_url(s["url"], secret_names)
    return {"version": RECORDING_VERSION, "started_at": started_at, "url": mask_url(url, secret_names),
            "steps": steps}


def _number_placeholders(steps: List[Dict[str, Any]]) -> None:
    """Give each masked field its own opaque label: ``{SECRET:<kind>-<n>}``, one ``n`` per distinct
    selector within that kind, in recording order (the same field typed twice keeps its label)."""
    labels: Dict[tuple, str] = {}
    counts: Dict[str, int] = {}
    for step in steps:
        value = step.get("value")
        if step.get("type") != "input" or not is_secret_placeholder(value):
            continue
        kind = value[len("{SECRET:"):-1]
        kind = kind if kind in SECRET_INPUT_TYPES + SECRET_AUTOCOMPLETE else "secret"
        key = (kind, step.get("selector"))
        if key not in labels:
            counts[kind] = counts.get(kind, 0) + 1
            labels[key] = "{SECRET:%s-%d}" % (kind, counts[kind])
        step["value"] = labels[key]


# Nesting budget for one URL: each route ``?``, nested value, decoding round and nested URL costs
# one level. Real redirect chains use a handful; a URL past the budget (``#`` followed by 1200
# ``?``, a value encoded dozens of times) is malformed or hostile, and recursing through it raised
# RecursionError out of ``build_recording``. Past the budget the URL fails CLOSED: its query and
# fragment are replaced whole rather than stored unchecked.
_MAX_URL_DEPTH = 48

# A nested value that is an absolute or scheme-relative URL (``https://u:pw@b.test/x``).
_ABS_URL_RE = re.compile(r"^(?:[a-zA-Z][a-zA-Z0-9+.-]*:)?//")


class _Unmaskable(Exception):
    """The URL is too deeply nested (or malformed) to mask part by part: fail closed."""


def _mask_params(text: str, secret_names: set, depth: int = 0) -> str:
    """``a=1&password=x`` with credential-named values replaced; non key=value text kept.

    A fragment route (``#/reset?token=x``) has its parameters after its FIRST ``?``, and only
    when the text before it is a route rather than parameters: a value may itself hold a ``?``
    (``code=x&next=/docs?q=help``), so splitting at the last ``?`` left ``code=x`` unmasked.
    A value that carries a nested URL (``next=/docs?token=x``, ``next=/x#code=x``,
    ``next=https://u:pw@b.test``, percent-encoded or not) is masked the same way, so the redirect
    target cannot smuggle a credential through. Raises ``_Unmaskable`` past ``_MAX_URL_DEPTH``.
    """
    prefix = ""
    while True:  # iterative, so a run of "?" costs budget rather than stack
        if depth > _MAX_URL_DEPTH:
            raise _Unmaskable
        route, qmark, params = text.partition("?")
        if not (qmark and "=" not in route and "&" not in route):
            break
        prefix, text, depth = prefix + route + qmark, params, depth + 1
    if "=" not in text:
        return prefix + text
    out = []
    for part in text.split("&"):
        key, eq, value = part.partition("=")
        name = urllib.parse.unquote_plus(key).strip()
        if eq and value and not is_secret_placeholder(value) and (
                name.lower() in secret_names or _SECRET_PARAM_RE.search(name)):
            value = "{SECRET:" + re.sub(r"[{}]", "", name) + "}"
        elif eq and value:
            value = _mask_nested(value, secret_names, depth + 1)
        out.append(key + eq + value)
    return prefix + "&".join(out)


def _mask_ref(text: str, secret_names: set, depth: int) -> str:
    """A URL or URL-like reference carried inside a parameter, credentials masked: an absolute
    URL goes through the full URL pass (userinfo, query, fragment); a path or route has its
    query and its fragment masked separately (``/x?foo=1#access_token=x``)."""
    if depth > _MAX_URL_DEPTH:
        raise _Unmaskable
    if _ABS_URL_RE.match(text):
        return _mask_url(text, secret_names, depth + 1)
    base, hash_, frag = text.partition("#")
    if hash_:
        return (_mask_params(base, secret_names, depth + 1) + hash_
                + _mask_params(frag, secret_names, depth + 1))
    return _mask_params(text, secret_names, depth + 1)


def _mask_nested(value: str, secret_names: set, depth: int = 0) -> str:
    """A parameter value with any credential in a URL it carries masked (``/docs?token=x``,
    ``/x#code=x``, ``https://u:pw@b.test``, or the percent-encoded form of any of them, one
    encoding layer per budget level); else ``value`` byte-for-byte."""
    if depth > _MAX_URL_DEPTH:
        raise _Unmaskable
    if any(c in value for c in "?#=@"):
        masked = _mask_ref(value, secret_names, depth + 1)
        if masked != value:
            return masked
    decoded = urllib.parse.unquote(value)
    if decoded == value:
        return value
    inner = _mask_nested(decoded, secret_names, depth + 1)
    if inner == decoded:
        return value  # nothing secret inside: keep the original encoding byte-for-byte
    return urllib.parse.quote(inner, safe="/:{}")


def _mask_url(text: str, names: set, depth: int) -> str:
    """``mask_url`` body; raises ``_Unmaskable`` instead of returning anything unchecked."""
    if depth > _MAX_URL_DEPTH:
        raise _Unmaskable
    try:
        parts = urllib.parse.urlsplit(text)
    except ValueError as exc:
        raise _Unmaskable from exc
    netloc = parts.netloc
    if "@" in netloc:
        userinfo, _, host = netloc.rpartition("@")
        user, colon, _pw = userinfo.partition(":")
        netloc = f"{user}:{{SECRET:url-password}}@{host}" if colon else netloc
    query = _mask_params(parts.query, names, depth + 1)
    fragment = _mask_params(parts.fragment, names, depth + 1)
    if (netloc, query, fragment) == (parts.netloc, parts.query, parts.fragment):
        return text  # untouched byte-for-byte (urlunsplit would normalize a bare "?" or "#")
    return urllib.parse.urlunsplit((parts.scheme, netloc, parts.path, query, fragment))


def _fail_closed_url(text: str) -> str:
    """``text`` up to its first ``?`` or ``#``, userinfo replaced, every query and fragment
    replaced whole: what an unmaskable URL is stored as."""
    match = re.search(r"[?#]", text)
    base, rest = (text[:match.start()], text[match.start():]) if match else (text, "")
    base = re.sub(r"^((?:[a-zA-Z][a-zA-Z0-9+.-]*:)?//)[^/?#]*@", r"\1{SECRET:url-userinfo}@", base)
    if "?" in rest.split("#", 1)[0]:
        base += "?{SECRET:url-query}"
    if "#" in rest:
        base += "#{SECRET:url-fragment}"
    return base


def mask_url(url: Any, secret_names: Any = ()) -> str:
    """``url`` with credentials removed: a ``user:password@`` password, and the value of every
    query or fragment parameter named like a credential (``password``, ``token``, ``code``,
    ``access_token``...) or named after a secret field this recording masked, including inside
    nested redirect targets. A URL too malformed or too deeply nested to check part by part
    fails closed (query and fragment replaced whole) rather than being stored as it came."""
    text = "" if url is None else str(url)
    if not text or is_secret_placeholder(text):
        return text
    names = {str(n).strip().lower() for n in secret_names if str(n).strip()}
    try:
        return _mask_url(text, names, 0)
    except (_Unmaskable, RecursionError):
        return _fail_closed_url(text)


def _buffer_event(events: List[Dict[str, Any]], event: Dict[str, Any]) -> None:
    """Append keeping at most ``MAX_RAW_EVENTS`` (oldest dropped first)."""
    events.append(event)
    if len(events) > MAX_RAW_EVENTS:
        del events[0]


def handle_cdp_message(msg: Dict[str, Any], events: List[Dict[str, Any]]) -> None:
    """Route one CDP message into the raw event buffer.

    ``Runtime.bindingCalled`` for our binding appends the recorder payload; a top-frame
    ``Page.frameNavigated`` appends a ``navigate`` event. Everything else is ignored.
    """
    method = msg.get("method")
    params = msg.get("params") or {}
    if method == "Runtime.bindingCalled" and params.get("name") == BINDING_NAME:
        try:
            payload = json.loads(params.get("payload") or "{}")
        except (json.JSONDecodeError, TypeError):
            return
        if isinstance(payload, dict):
            _buffer_event(events, payload)
    elif method == "Page.frameNavigated":
        frame = params.get("frame") or {}
        if frame.get("parentId"):
            return
        url = str(frame.get("url") or "").strip()
        if url and not url.startswith(("about:", "chrome://", "devtools://", "chrome-error://")):
            _buffer_event(events, {"t": time.time() * 1000.0, "type": "navigate", "url": url})


def recordings_dir() -> Path:
    """``<HERMES_HOME>/recordings``, resolved per call so the active profile wins."""
    from hermes_constants import get_hermes_home

    return get_hermes_home() / "recordings"


def _restrict_to_owner(path: Path) -> None:
    """Make ``path`` readable and writable by its owner only (a no-op on Windows).

    Best-effort: a filesystem that does not carry POSIX modes (FAT, a network share) keeps the
    default permissions rather than failing the save.
    """
    try:
        os.chmod(path, 0o700 if path.is_dir() else 0o600)
    except OSError:
        pass


def safe_slug(slug: str) -> str:
    """The file-name stem ``save_recording`` uses for ``slug`` (lowercase, ``a-z0-9-`` only)."""
    return re.sub(r"[^a-z0-9]+", "-", (slug or "recording").strip().lower()).strip("-") or "recording"


def save_recording(recording: Dict[str, Any], slug: str, directory: Optional[Path] = None) -> Path:
    """Write ``<dir>/<slug>-<UTC timestamp>.json`` and return its path.

    Owner-only: a recording holds what the user typed (a password the masking missed, an API key
    typed into a plain field, the prompts themselves), so neither the directory nor the file may be
    readable by another local account.
    """
    rec_dir = directory or recordings_dir()
    rec_dir.mkdir(parents=True, exist_ok=True)
    _restrict_to_owner(rec_dir)
    safe = safe_slug(slug)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = rec_dir / f"{safe}-{stamp}.json"
    n = 2
    while path.exists():
        path = rec_dir / f"{safe}-{stamp}-{n}.json"
        n += 1
    path.write_text(json.dumps(recording, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    _restrict_to_owner(path)
    return path


def _mtime(path: Path) -> float:
    """``stat`` mtime for sorting, or 0.0 when the file vanished mid-listing."""
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def list_recordings(directory: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Saved recordings, newest first, with step counts and start URLs."""
    rec_dir = directory or recordings_dir()
    if not rec_dir.is_dir():
        return []
    out: List[Dict[str, Any]] = []
    for path in sorted(rec_dir.glob("*.json"), key=_mtime, reverse=True):
        entry: Dict[str, Any] = {"path": str(path), "name": path.name}
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
            entry.update(url=doc.get("url", ""), started_at=doc.get("started_at", ""),
                         steps=len(doc.get("steps") or []))
        except (OSError, ValueError, AttributeError):
            entry["error"] = "unreadable"
        out.append(entry)
    return out
