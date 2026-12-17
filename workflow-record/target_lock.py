"""One recorder per browser tab, across every process on this OS account.

Each profile's plugin host is its own process (core serves a secondary profile's plugin routes
through that profile's host), so ``TeachSession``'s in-process lock cannot see a recorder another
profile started on the same tab. Two recorders on one tab both inject the recorder script and
binding, so each sees (and saves) the other's steps twice over. The tab is the real shared
boundary: recorders on different tabs of the same browser attach to different targets and never
see each other's events.

The claim is an OS lock (``flock`` / ``msvcrt.locking``) on a file named by a hash of the
canonical tab identity, so:

* it dies with its process: a crashed or killed host never leaves a stale claim behind;
* the file name carries no endpoint, relay token or tab id (only a sha256 of them);
* it lives under the OS account's home (from the password database, not ``$HOME``), because core
  starts each profile's host with its own ``HOME`` and ``TMPDIR``; a lock dir under either would
  give every profile a private lock and stop nothing.
"""

from __future__ import annotations

import hashlib
import ipaddress
import os
import urllib.parse
from pathlib import Path
from typing import Optional

if os.name == "nt":  # pragma: no cover - exercised on the Windows CI row
    import msvcrt
else:
    import fcntl


def _account_home() -> Path:
    """The OS account's home, never ``$HOME`` (profile hosts run with a per-profile ``HOME``)."""
    try:
        import pwd
        return Path(pwd.getpwuid(os.getuid()).pw_dir)
    except (ImportError, KeyError, OSError, AttributeError):
        pass
    base = os.environ.get("LOCALAPPDATA")  # Windows: per-account, not rewritten per profile
    return Path(base) if base else Path(os.path.expanduser("~"))


def default_lock_dir() -> Path:
    """Where tab claims live: one directory for every profile and process of this account."""
    return _account_home() / ".cache" / "hermes-workflow-record" / "tab-locks"


def _canonical_host(host: str) -> str:
    host = (host or "").strip("[]").lower()
    if host == "localhost":
        return "loopback"
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return host
    return "loopback" if ip.is_loopback or ip.is_unspecified else ip.compressed


def browser_identity(ws_url: str) -> str:
    """The browser behind ``ws_url``, independent of how the endpoint is spelled.

    A resolved endpoint ends in ``/devtools/browser/<id>``: that id names the running browser, so
    ``localhost``/``127.0.0.1``/a relay to the same browser all agree. Without it, the endpoint's
    host (loopback spellings folded together) and port. Never the query or user info: a relay's
    token says nothing about which browser it reaches.
    """
    try:
        parts = urllib.parse.urlsplit((ws_url or "").strip())
        port = parts.port
    except ValueError:
        return "unparsed:" + (ws_url or "")
    marker = "/devtools/browser/"
    path = parts.path or ""
    if marker in path.lower():
        browser = path[path.lower().index(marker) + len(marker):].strip("/")
        if browser:
            return "browser:" + browser.lower()
    default = 443 if parts.scheme.lower() in ("wss", "https") else 80
    return f"endpoint:{_canonical_host(parts.hostname or '')}:{port or default}"


def target_key(ws_url: str, target_id: str) -> str:
    """The lock-file stem for tab ``target_id`` of the browser at ``ws_url`` (a hash: no secrets)."""
    raw = browser_identity(ws_url) + "\0" + (target_id or "").strip().upper()
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class TargetBusy(RuntimeError):
    """Another recorder (any process of this account) holds the tab."""


class TargetLock:
    """An exclusive, non-blocking OS lock on one tab; ``release`` is idempotent.

    On POSIX the file is unlinked while still locked, and an acquirer that locked a file
    which has since been unlinked or replaced retries on the current one, so finished claims
    leave nothing behind and two holders can never sit on different inodes of one name.
    """

    def __init__(self, path: Path, fd: int) -> None:
        self.path = path
        self._fd: Optional[int] = fd

    @property
    def held(self) -> bool:
        return self._fd is not None

    @classmethod
    def acquire(cls, ws_url: str, target_id: str, lock_dir: Optional[Path] = None) -> "TargetLock":
        directory = Path(lock_dir) if lock_dir is not None else default_lock_dir()
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = directory / (target_key(ws_url, target_id) + ".lock")
        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
        for _attempt in range(20):
            fd = os.open(str(path), flags, 0o600)
            try:
                if os.name == "nt":  # pragma: no cover
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                os.close(fd)
                raise TargetBusy("another recorder holds this tab") from None
            if os.name != "nt":
                try:
                    current = os.stat(str(path), follow_symlinks=False)
                except FileNotFoundError:
                    current = None
                mine = os.fstat(fd)
                if current is None or (current.st_ino, current.st_dev) != (mine.st_ino, mine.st_dev):
                    os.close(fd)  # the previous holder unlinked it after we opened: lock the live one
                    continue
            return cls(path, fd)
        raise TargetBusy("the tab's claim kept changing hands")

    def release(self) -> None:
        fd, self._fd = self._fd, None
        if fd is None:
            return
        try:
            if os.name == "nt":  # pragma: no cover
                try:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
            else:
                try:
                    os.unlink(str(self.path))  # still locked: no one can be holding this inode
                except OSError:
                    pass
        finally:
            os.close(fd)  # closing drops the OS lock whatever happened above
