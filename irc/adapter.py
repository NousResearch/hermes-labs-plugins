"""IRC Platform Adapter for Hermes Agent — stdlib asyncio only, zero external dependencies.

config.yaml ``gateway.platforms.irc.extra`` keys: server, port (6697 with TLS, 6667 without), nickname (hermes-bot), channel,
use_tls (true), ca_bundle, allow_invalid_ssl (false), server_password, nickserv_password, sasl_username (nickname), sasl_password,
allowed_users, max_message_length (450).
Env vars override config.yaml: IRC_SERVER, IRC_PORT, IRC_NICKNAME, IRC_CHANNEL, IRC_USE_TLS, IRC_CA_BUNDLE,
IRC_ALLOW_INVALID_SSL, IRC_SERVER_PASSWORD, IRC_NICKSERV_PASSWORD, IRC_SASL_USERNAME, IRC_SASL_PASSWORD.
"""

import asyncio
import base64
import datetime
import contextlib
import logging
import os
import re
import ssl
import time
import uuid
from typing import Any, Optional

from gateway.platforms._shared import (
    coerce_port, get_scoped_secret as _get_scoped_secret, seed_extra_from_env as _seed_extra_from_env, send_error
)
from gateway.platforms.base import BasePlatformAdapter, SendResult
from gateway.platforms.helpers import (
    EMPHASIS_RULES, MD_LINK_LABEL, cancel_task, link_label_and_url, send_chunks, strip_prose_markdown)
from gateway.platforms.event import MessageEvent, MessageType
from gateway.config import Platform

from ._i18n import t


logger = logging.getLogger(__name__)

# Hermes' own boolean words (``utils.booleans.parse_bool``, which is not part of the plugin contract).
_YES, _NO = {"1", "true", "yes", "on"}, {"0", "false", "no", "off"}
# Numerics that refuse the login for good: reconnecting with the same settings cannot succeed.
_LOGIN_REFUSED = {
    "463": ("host_denied", "IRC server does not accept connections from this host"),
    "464": ("auth_rejected", "IRC server rejected the password (check IRC_SERVER_PASSWORD)"),
    "465": ("banned", "IRC server has banned this client"),
}
# A path that dies without closing the socket (NAT, Wi-Fi or VPN change, sleep) looks like silence. Servers PING an
# idle client every minute or two, so a healthy link never stays silent this long.
_IDLE_SECONDS = 120.0
_PONG_SECONDS = 60.0  # then our own PING must bring something back
_LIBERA_WARNING = ("Libera.Chat does not allow autonomous AI clients and may ban this bot. Use your own IRC server "
                   "(for example Ergo) or a network that permits them.")
_INVALID_SSL_WARNING = ("TLS certificate and hostname verification are disabled (allow_invalid_ssl). The connection "
                        "is encrypted but not authenticated (vulnerable to MITM); use only with servers you control.")
# The server turned a JOIN down: no such channel, too many, full, invite-only, banned, key needed, nick not registered.
_JOIN_REFUSED = {"403", "405", "471", "473", "474", "475", "477"}
# Logins this process has seen accepted (hashes of :meth:`IRCAdapter._login`). Every reconnect builds a new adapter, so
# the adapter itself cannot remember one.
_accepted_logins: set[int] = set()
_invalid_ssl_warned = False
_EOF = object()  # _standalone_send: server closed the connection
_MARKDOWN_RULES = (
    *EMPHASIS_RULES,
    (r"```\w*\n?", ""),  # stray code fences
    (r"!\[([^\]]*)\]\(([^)]+)\)", r"\2"),  # images → url (must precede links)
    (r"\[(" + MD_LINK_LABEL + r")\]\(([^)]+)\)", link_label_and_url),  # links → text (url)
)


# ── IRC protocol helpers ─────────────────────────────────────────────────────

def _parse_irc_message(raw: str) -> dict:
    """Parse a raw IRC line into ``{"prefix", "command", "params"}``."""
    prefix, trailing = "", ""
    if raw.startswith(":"):
        prefix, _, raw = raw[1:].partition(" ")
    if " :" in raw:
        raw, trailing = raw.split(" :", 1)
    parts = raw.split()
    params = parts[1:] if len(parts) > 1 else []
    if trailing:
        params.append(trailing)
    return {"prefix": prefix, "command": parts[0] if parts else "", "params": params}


def _extract_nick(prefix: str) -> str:
    """Extract nickname from IRC prefix (nick!user@host)."""
    return prefix.split("!")[0]


def _ms_id() -> str:
    return str(int(time.time() * 1000))


def _env_or_extra(extra: dict, env: str, key: str, default: Any = "") -> Any:
    """Env var overrides config.yaml ``extra``."""
    return _get_scoped_secret(env) or extra.get(key, default)


def _is_libera(server: str) -> bool:
    host = server.strip().rstrip(".").lower()
    return host == "libera.chat" or host.endswith(".libera.chat")


def _bool_option(extra: dict, env: str, key: str, *, default: bool, warning: str) -> bool:
    raw = (_get_scoped_secret(env) or "").strip()
    value, where = (raw, env) if raw else (extra.get(key), f"platforms.irc {key}")
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    word = str(value).strip().lower()
    if word and word not in _YES | _NO:
        logger.warning(warning, where)
    return (word not in _NO) if default else (word in _YES)


def _use_tls(extra: dict) -> bool:
    """TLS unless explicitly turned off: passwords go over this connection, so a typo never means plain text."""
    return _bool_option(
        extra, "IRC_USE_TLS", "use_tls", default=True,
        warning="IRC: %s is neither yes nor no, so TLS stays on. Set it to false for a server without TLS.")


def _allow_invalid_ssl(extra: dict) -> bool:
    """Certificate verification stays on unless explicitly opted out."""
    return _bool_option(
        extra, "IRC_ALLOW_INVALID_SSL", "allow_invalid_ssl", default=False,
        warning="IRC: %s is neither yes nor no, so TLS certificate verification stays on. Set it to true to opt in.")


def _ca_bundle(extra: dict) -> str:
    """Optional custom CA bundle path (env overrides config.yaml), with ``~`` expanded."""
    raw = (_get_scoped_secret("IRC_CA_BUNDLE") or "").strip() or str(extra.get("ca_bundle") or "").strip()
    return os.path.expanduser(raw) if raw else ""


def _default_port(use_tls: bool) -> int:
    return 6697 if use_tls else 6667


def _server_channel(config) -> tuple:
    extra = getattr(config, "extra", {}) or {}
    return _env_or_extra(extra, "IRC_SERVER", "server"), _env_or_extra(extra, "IRC_CHANNEL", "channel")


def _chunk_paragraph(paragraph: str, limit: int) -> list[str]:
    """Split one line into UTF-8 chunks of at most ``limit`` bytes, preferring space boundaries."""
    chunks: list[str] = []
    while paragraph:
        if len(paragraph.encode("utf-8")) <= limit:
            chunks.append(paragraph)
            break
        # Binary search for the largest character prefix that fits within limit
        low, high, split_at = 1, len(paragraph), 0
        while low <= high:
            mid = (low + high) // 2
            if len(paragraph[:mid].encode("utf-8")) <= limit:
                split_at, low = mid, mid + 1
            else:
                high = mid - 1
        space = paragraph.rfind(" ", 0, split_at)
        if space > split_at // 3:
            split_at = space
        chunks.append(paragraph[:split_at].rstrip())
        paragraph = paragraph[split_at:].lstrip()
    return chunks


def _privmsg_budget(target: str) -> int:
    """Payload bytes left in a 510-byte line after ``PRIVMSG <target> :`` and CRLF."""
    return 510 - (len(f"PRIVMSG {target} :".encode()) + 2)


def _split_lines(paragraphs, limit: int) -> list[str]:
    return [chunk for paragraph in paragraphs for chunk in _chunk_paragraph(paragraph, limit)]


def _encode_line(line: str) -> bytes:
    return (line + "\r\n").encode("utf-8")


def _ssl_ctx(use_tls: bool, *, ca_bundle: str = "", allow_invalid_ssl: bool = False) -> Optional[ssl.SSLContext]:
    global _invalid_ssl_warned
    if not use_tls:
        return None
    if allow_invalid_ssl:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        if not _invalid_ssl_warned:
            _invalid_ssl_warned = True
            logger.warning("IRC: %s", _INVALID_SSL_WARNING)
        return ctx
    return ssl.create_default_context(cafile=ca_bundle or None)


_SASL_FAIL = {"902", "904", "905", "906", "908"}


def _sasl_step(command: str, params: list, username: str, password: str) -> Optional[list[str]]:
    """Lines to send for one step of SASL PLAIN, or None when the line is not part of it."""
    if command == "CAP" and len(params) >= 3 and params[1] in ("ACK", "NAK"):
        return ["AUTHENTICATE PLAIN"] if params[1] == "ACK" and "sasl" in params[2].split() else ["CAP END"]
    if command == "AUTHENTICATE" and params and params[0] == "+":
        token = base64.b64encode(f"{username}\0{username}\0{password}".encode()).decode()
        lines = [f"AUTHENTICATE {token[i:i + 400]}" for i in range(0, len(token), 400)]
        return lines + ["AUTHENTICATE +"] if len(token) % 400 == 0 else lines
    if command == "903" or command in _SASL_FAIL:
        return ["CAP END"]
    return None


# ── IRC Adapter ──────────────────────────────────────────────────────────────

class IRCAdapter(BasePlatformAdapter):
    """Async IRC adapter implementing the BasePlatformAdapter interface."""

    SUPPORTS_MESSAGE_EDITING = False  # a line once sent stays: streaming would leave cursors and duplicates
    serial_receive_loop = True  # the read loop awaits each PRIVMSG before reading the next line

    def __init__(self, config, **kwargs):
        super().__init__(config=config, platform=Platform("irc"))
        extra = getattr(config, "extra", {}) or {}
        self.server = _env_or_extra(extra, "IRC_SERVER", "server")
        self.use_tls = _use_tls(extra)
        self.ca_bundle = _ca_bundle(extra)
        self.allow_invalid_ssl = _allow_invalid_ssl(extra)
        default_port = _default_port(self.use_tls)
        self.port = coerce_port(_env_or_extra(extra, "IRC_PORT", "port", default_port), default_port)
        self.nickname = _env_or_extra(extra, "IRC_NICKNAME", "nickname", "hermes-bot")
        self.channel = _env_or_extra(extra, "IRC_CHANNEL", "channel")
        self.server_password = _env_or_extra(extra, "IRC_SERVER_PASSWORD", "server_password")
        self.nickserv_password = _env_or_extra(extra, "IRC_NICKSERV_PASSWORD", "nickserv_password")
        self.sasl_username = _env_or_extra(extra, "IRC_SASL_USERNAME", "sasl_username") or self.nickname
        self.sasl_password = _env_or_extra(extra, "IRC_SASL_PASSWORD", "sasl_password")
        self.allowed_users: list = extra.get("allowed_users", [])
        # IRC nicks are case-insensitive — normalise for lookups
        self._allowed_users_lower: set = {u.lower() for u in self.allowed_users if isinstance(u, str)}
        max_msg = extra.get("max_message_length")
        if max_msg is None:
            with contextlib.suppress(Exception):
                from gateway.platform_registry import platform_registry
                max_msg = platform_registry.get("irc").max_message_length
        self.max_message_length = int(max_msg or 450)
        self._reader: Optional[asyncio.StreamReader] = None
        self._writer: Optional[asyncio.StreamWriter] = None
        self._recv_task: Optional[asyncio.Task] = None
        self._current_nick = self.nickname
        self._nick_taken = False  # our nick was in use at login: we run under a suffixed one for now
        self._registered = False  # IRC registration complete
        self._registration_event = asyncio.Event()  # registration settled: welcomed, refused or closed
        self._registration_error: Optional[tuple[str, str, bool]] = None  # (code, message, retryable)

    @property
    def name(self) -> str:
        return "IRC"

    def _login(self) -> int:
        return hash((self.server.lower(), self.port, self.nickname, self.server_password))

    def _fail(self, code: str, message: str, *, retryable: bool) -> bool:
        self._set_fatal_error(code, message, retryable=retryable)
        return False

    async def connect(self, *, is_reconnect: bool = False) -> bool:
        """Connect to the IRC server, register, and join the channel."""
        if not self.server or not self.channel:
            logger.error("IRC: server and channel must be configured")
            return self._fail("config_missing", "IRC_SERVER and IRC_CHANNEL must be set", retryable=False)
        if _is_libera(self.server):
            logger.warning("IRC: %s", _LIBERA_WARNING)
        # Prevent two profiles from using the same IRC identity
        if not self._acquire_platform_lock("irc", f"{self.server}:{self.nickname}", f"IRC identity {self.nickname}@{self.server}"):
            return False
        try:
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(
                    self.server, self.port,
                    ssl=_ssl_ctx(self.use_tls, ca_bundle=self.ca_bundle, allow_invalid_ssl=self.allow_invalid_ssl)),
                timeout=30.0)
        except Exception as e:
            logger.error("IRC: failed to connect to %s:%s — %s", self.server, self.port, e)
            return self._fail("connect_failed", str(e), retryable=True)
        if self.server_password:
            await self._send_raw(f"PASS {self.server_password}")
        if self.sasl_password:
            await self._send_raw("CAP REQ :sasl")
        await self._send_raw(f"NICK {self.nickname}")
        await self._send_raw(f"USER {self.nickname} 0 * :Hermes Agent")
        self._registration_error = None
        self._current_nick, self._nick_taken = self.nickname, False
        self._recv_task = asyncio.create_task(self._receive_loop())
        try:  # wait for registration (001 RPL_WELCOME)
            await asyncio.wait_for(self._registration_event.wait(), timeout=30.0)
        except TimeoutError:
            logger.error("IRC: registration timed out")
            await self.disconnect()
            return self._fail("registration_timeout", "IRC server did not send RPL_WELCOME", retryable=True)
        if not self._registered:
            code, message, retryable = self._registration_error or (
                "registration_closed", "IRC server closed the connection during login", True)
            logger.error("IRC: %s", message)
            await self.disconnect()
            return self._fail(code, message, retryable=retryable)
        try:
            if self.nickserv_password:
                await self._send_raw(f"PRIVMSG NickServ :IDENTIFY {self.nickserv_password}")
                await asyncio.sleep(2)  # Give NickServ time to process
            await self._send_raw(f"JOIN {self.channel}")
            lost = self._recv_task.done()  # nobody is reading any more, so nobody would notice later
        except OSError:
            lost = True
        if lost:
            await self.disconnect()
            return self._fail("connection_lost", "IRC connection closed right after login", retryable=True)
        self._mark_connected()
        logger.info("IRC: connected to %s:%s as %s, joined %s", self.server, self.port, self._current_nick, self.channel)
        self._wire_plugin_handlers(None)
        return True

    async def disconnect(self) -> None:
        """Quit and close the connection."""
        with contextlib.suppress(Exception):
            self._release_platform_lock()
        self._mark_disconnected()
        if self._writer and not self._writer.is_closing():
            with contextlib.suppress(Exception):
                await self._send_raw("QUIT :" + t("quit_message"))
                await asyncio.sleep(0.5)
            with contextlib.suppress(Exception):
                self._writer.close()
                await self._writer.wait_closed()
        await cancel_task(self._recv_task)
        self._reader = None
        self._writer = None
        self._registered = False
        self._registration_event.clear()

    async def send(self, chat_id: str, content: str, reply_to: Optional[str] = None,
                   metadata: Optional[dict[str, Any]] = None):
        if not self._writer or self._writer.is_closing():
            return SendResult(success=False, error="Not connected")
        # As in _standalone_send: a target is one word, so none of these may end or split the line.
        # Outer spaces are dropped first: a saved home channel such as "#ops " has always been delivered.
        chat_id = str(chat_id).strip(" ")
        if not chat_id or any(ch in chat_id for ch in ("\r", "\n", "\x00", " ")):
            return SendResult(success=False, error="chat_id contains illegal IRC characters")

        async def send_one(line: str) -> SendResult:
            try:
                if not await self._send_raw(f"PRIVMSG {chat_id} :{line}"):
                    return SendResult(success=False, error="Not connected")
                await asyncio.sleep(0.3)  # Basic flood protection
            except Exception as e:
                return SendResult(success=False, error=str(e))
            return SendResult(success=True, message_id=_ms_id())

        return await send_chunks(self._split_message(content, chat_id), send_one)

    async def send_typing(self, chat_id: str, metadata=None) -> None:
        """IRC has no typing indicator — no-op."""

    async def get_chat_info(self, chat_id: str) -> dict[str, Any]:
        return {"name": chat_id, "type": "group" if _is_irc_channel(chat_id) else "dm"}

    def _split_message(self, content: str, target: str) -> list[str]:
        """Split a long message into IRC-safe chunks (510-byte line limit minus PRIVMSG overhead)."""
        # Per-paragraph CR/NUL stripping, as in _standalone_send: a bare CR would end the line early.
        paragraphs = [q for p in self._strip_markdown(content).split("\n") if (q := _strip_irc_control_chars(p)).strip()]
        return _split_lines(paragraphs, min(self.max_message_length, _privmsg_budget(target))) or [""]

    @staticmethod
    def _strip_markdown(text: str) -> str:
        """Convert basic markdown to plain text for IRC; code stays as written."""

        def strip(prose: str) -> str:
            for pattern, repl in _MARKDOWN_RULES:
                prose = re.sub(pattern, repl, prose)
            return prose

        return strip_prose_markdown(text, strip)

    async def _send_raw(self, line: str) -> bool:
        """Send a raw IRC protocol line; False when the connection is gone and nothing was written."""
        if not self._writer or self._writer.is_closing():
            return False
        self._writer.write(_encode_line(line))
        await self._writer.drain()
        return True

    async def _read(self) -> bytes:
        """The next bytes; empty once the server closed the connection or stopped answering."""
        with contextlib.suppress(TimeoutError):
            return await asyncio.wait_for(self._reader.read(4096), _IDLE_SECONDS)
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(_PONG_SECONDS):
                await self._send_raw(f"PING :{self.server}")
                return await self._reader.read(4096)
        logger.warning("IRC: nothing from %s for %.0f seconds, the connection is dead",
                       self.server, _IDLE_SECONDS + _PONG_SECONDS)
        self._writer.transport.abort()  # a polite close would wait for a peer that is gone
        return b""

    async def _receive_loop(self) -> None:
        """Main receive loop — reads lines and dispatches them."""
        buffer = b""
        try:
            while self._reader and not self._reader.at_eof():
                if not (data := await self._read()):
                    break
                buffer += data
                while b"\r\n" in buffer:
                    line, buffer = buffer.split(b"\r\n", 1)
                    try:
                        await self._handle_line(line.decode("utf-8", errors="replace"))
                    except Exception as e:
                        logger.warning("IRC: error handling line: %s", e)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.error("IRC: receive loop error: %s", e)
        finally:
            self._registration_event.set()  # closed before the welcome: connect() must not sit out its timeout
            if self.is_connected:
                logger.warning("IRC: connection lost, marking disconnected")
                self._set_fatal_error("connection_lost", "IRC connection closed unexpectedly", retryable=True)
                await self._notify_fatal_error()

    async def _handle_line(self, raw: str) -> None:
        """Dispatch a single IRC protocol line."""
        msg = _parse_irc_message(raw)
        command, params = msg["command"], msg["params"]
        if command == "PING":
            await self._send_raw(f"PONG :{params[0] if params else ''}")
            if self._registered and self._nick_taken:  # the server's PINGs are the timer
                await self._send_raw(f"NICK {self.nickname}")
        elif command == "001":  # RPL_WELCOME — registration complete
            self._registered = True
            _accepted_logins.add(self._login())
            self._registration_event.set()
            if params:
                self._current_nick = params[0]  # server may confirm our nick
        elif not self._registered and (command in _LOGIN_REFUSED or command in ("432", "ERROR")):
            # ERROR also covers passing trouble (reconnecting too fast), and services may hold a nickname for a
            # while (432), so these two stay retryable.
            code, message = _LOGIN_REFUSED.get(command, ("registration_closed", "IRC server refused the login"))
            if command == "432":  # the server now waits for another NICK, so no welcome follows
                code, message = "nick_rejected", f"IRC server refused the nickname {self._current_nick} (check IRC_NICKNAME)"
            passing = command not in _LOGIN_REFUSED
            if command == "464" and self._login() in _accepted_logins:
                # The same password worked before, so the server is likely restarting or its accounts are away. The
                # gateway's retry queue tries again after 30 s, then ever slower up to 5 minutes.
                passing, message = True, ("IRC server rejected the password it accepted earlier; Hermes keeps trying "
                                          "(if it was changed, update IRC_SERVER_PASSWORD)")
            reason = params if command == "ERROR" else params[1:]  # a numeric's first parameter is our nick
            detail = f"{message}: {reason[-1]}" if reason else message
            self._registration_error = self._registration_error or (code, detail, passing)
            self._registration_event.set()
        elif command == "433" and not self._registered:  # ERR_NICKNAMEINUSE — retry: hermes_, hermes_1, hermes_2...
            self._nick_taken = True
            if suffix_match := re.search(r"_(\d+)$", self._current_nick):
                self._current_nick = f"{self.nickname.rstrip('_0123456789')}_{int(suffix_match.group(1)) + 1}"
            else:
                self._current_nick = self.nickname + ("_" if self._current_nick == self.nickname else "_1")
            await self._send_raw(f"NICK {self._current_nick}")
        elif command in _JOIN_REFUSED and len(params) >= 2 and _is_own_channel(params[1], self.channel):
            # Not fatal: private messages and the other channels still work.
            logger.error("IRC: could not join %s: %s (%s)", params[1], params[-1], command)
        elif command == "PRIVMSG" and len(params) >= 2:
            await self._handle_privmsg(_extract_nick(msg["prefix"]), params[0], params[1])
        elif command == "NICK" and params and _extract_nick(msg["prefix"]).lower() == self._current_nick.lower():
            self._current_nick = params[0]  # track our own nick changes
            self._nick_taken = False  # ours again, or the network renamed us: do not fight it
        elif self.sasl_password and not self._registered and (
                lines := _sasl_step(command, params, self.sasl_username, self.sasl_password)):
            if command in _SASL_FAIL:
                logger.error("IRC: SASL login as %s failed: %s (%s)", self.sasl_username, params[-1] if params else "", command)
            for line in lines:
                await self._send_raw(line)

    async def _handle_privmsg(self, sender_nick: str, target: str, text: str) -> None:
        if sender_nick.lower() == self._current_nick.lower():
            return  # our own message
        if text.startswith("\x01ACTION ") and text.endswith("\x01"):
            text = f"* {sender_nick} {text[8:-1]}"  # CTCP ACTION (/me)
        if text.startswith("\x01"):
            return  # other CTCP
        is_channel = _is_irc_channel(target)
        # In channels, only respond if addressed (nick: / nick, / nick )
        if is_channel:
            for prefix in (f"{self._current_nick}:", f"{self._current_nick},", f"{self._current_nick} "):
                if text.lower().startswith(prefix.lower()):
                    text = text[len(prefix):].strip()
                    break
            else:
                return
        if self._allowed_users_lower and sender_nick.lower() not in self._allowed_users_lower:
            logger.debug("IRC: ignoring message from unauthorized user %s", sender_nick)
            return
        await self._dispatch_message(text=text, chat_id=target if is_channel else sender_nick,
                                     chat_type="group" if is_channel else "dm",
                                     user_id=sender_nick, user_name=sender_nick)

    async def _dispatch_message(self, text: str, chat_id: str, chat_type: str, user_id: str, user_name: str) -> None:
        """Build a MessageEvent and hand it to the base class handler."""
        if not self._message_handler:
            return
        source = self.build_source(
            chat_id=chat_id, chat_name=chat_id, chat_type=chat_type, user_id=user_id, user_name=user_name)
        # Native admission deduplicates by message ID; distinct lines can arrive in one millisecond.
        await self.handle_message(MessageEvent(text=text, message_type=MessageType.TEXT, source=source,
                                               message_id=uuid.uuid4().hex, timestamp=datetime.datetime.now()))


# ── Plugin hooks ──────────────────────────────────────────────────────

def check_requirements() -> bool:
    """Nothing to install. Whether IRC is configured is ``validate_config``: it also reads config.yaml."""
    return True


def validate_config(config) -> bool:
    """Validate that the platform config (env or config.yaml) has enough info to connect."""
    server, channel = _server_channel(config)
    return bool(server and channel)


def interactive_setup() -> None:
    """`hermes gateway setup` flow (lazy hermes_cli imports keep the plugin importable outside the CLI)."""
    from hermes_cli.cli_output import print_header, print_info, print_success, print_warning, prompt, prompt_yes_no
    from hermes_cli.config import get_env_value, save_env_value
    from hermes_cli.setup_platforms import declines_reconfigure

    def info(*lines: str) -> None:
        for line in lines:
            print_info(line)

    def _required(label: str, env: str, default: str, what: str) -> bool:
        value = prompt(label, default=default)
        if not value:
            print_warning(f"{what} is required — skipping IRC setup")
            return False
        save_env_value(env, value.strip())
        return True
    print_header("IRC")
    existing_server = get_env_value("IRC_SERVER")
    if declines_reconfigure("IRC", "Reconfigure IRC?", "IRC_SERVER"):
        return
    info("Connect Hermes to an IRC network. Uses Python stdlib — no extra packages needed.",
         "   Use your own server (Ergo, InspIRCd) or a network that permits AI clients. Libera.Chat does not.")
    print()
    if not _required("IRC server hostname (e.g. irc.example.org)", "IRC_SERVER", existing_server or "", "Server"):
        return
    if _is_libera(get_env_value("IRC_SERVER") or ""):
        print_warning(_LIBERA_WARNING)
    use_tls = prompt_yes_no("Use TLS (recommended)?", True)
    save_env_value("IRC_USE_TLS", "true" if use_tls else "false")
    if use_tls:
        existing_ca = get_env_value("IRC_CA_BUNDLE") or ""
        existing_invalid = get_env_value("IRC_ALLOW_INVALID_SSL") or ""
        if ca_bundle := prompt("Custom CA bundle path (PEM, leave blank for system CAs)", default=existing_ca).strip():
            save_env_value("IRC_CA_BUNDLE", ca_bundle)
            if existing_invalid:
                save_env_value("IRC_ALLOW_INVALID_SSL", "false")
        else:
            if existing_ca:
                save_env_value("IRC_CA_BUNDLE", "")
            if prompt_yes_no("Accept invalid/self-signed TLS certificates? (not recommended)",
                             existing_invalid.strip().lower() in _YES):
                save_env_value("IRC_ALLOW_INVALID_SSL", "true")
                print_warning(_INVALID_SSL_WARNING)
            elif existing_invalid:
                save_env_value("IRC_ALLOW_INVALID_SSL", "false")
    default_port = "6697" if use_tls else "6667"
    port = prompt(f"Port (default {default_port})", default=get_env_value("IRC_PORT") or "")
    if port:
        try:
            save_env_value("IRC_PORT", str(int(port)))
        except ValueError:
            print_warning(f"Invalid port — using default {default_port}")
    elif get_env_value("IRC_PORT"):
        save_env_value("IRC_PORT", "")  # user cleared the prompt; drop the override
    for label, env, what in (("Bot nickname (e.g. hermes-bot)", "IRC_NICKNAME", "Nickname"),
                             ("Channel to join (e.g. #hermes — comma-separate for multiple)", "IRC_CHANNEL", "Channel")):
        if not _required(label, env, get_env_value(env) or "", what):
            return
    print()
    info("🔑 Optional authentication", "   Leave blank to skip.")
    for question, label, env in (
        ("Configure a server password (PASS command)?", "Server password", "IRC_SERVER_PASSWORD"),
        ("Identify with NickServ on connect?", "NickServ password", "IRC_NICKSERV_PASSWORD")):
        if prompt_yes_no(question, False) and (secret := prompt(label, password=True)):
            save_env_value(env, secret)
    print()
    info("🔒 Access control: restrict who can message the bot",
         "   IRC nicks are not authenticated — anyone can claim any nick.",
         "   For public channels, pair with NickServ-only mode on your network",
         "   if you want stronger identity guarantees.")
    if prompt_yes_no("Allow all users in the channel to talk to the bot?", False):
        save_env_value("IRC_ALLOW_ALL_USERS", "true")
        save_env_value("IRC_ALLOWED_USERS", "")
        print_warning("⚠️  Open access — any nick in the channel can command the bot.")
    else:
        save_env_value("IRC_ALLOW_ALL_USERS", "false")
        allowed = prompt("Allowed nicks (comma-separated, leave empty to deny everyone)",
                         default=get_env_value("IRC_ALLOWED_USERS") or "")
        if allowed:
            save_env_value("IRC_ALLOWED_USERS", allowed.replace(" ", ""))
            print_success("Allowlist configured")
        else:
            save_env_value("IRC_ALLOWED_USERS", "")
            print_info("No nicks allowed — the bot will ignore all messages until you add nicks.")
    print()
    print_success("IRC configuration saved to ~/.hermes/.env")
    print_info("Restart the gateway for changes to take effect: hermes gateway restart")


def is_connected(config) -> bool:
    """Check whether IRC is configured (env or config.yaml)."""
    return validate_config(config)


def _env_enablement() -> dict | None:
    """``env_enablement_fn``: seed ``PlatformConfig.extra`` from the profile's env BEFORE adapter construction;
    ``None`` when IRC isn't minimally configured. Passwords also live in extra for back-compat with
    config.yaml users; env wins at construct time. Home channel defaults to IRC_CHANNEL so cron
    ``deliver=irc`` has a target without extra config."""
    server = _get_scoped_secret("IRC_SERVER", "").strip()
    channel = _get_scoped_secret("IRC_CHANNEL", "").strip()
    if not (server and channel):
        return None
    seed = _seed_extra_from_env((
        ("IRC_PORT", "port", int), ("IRC_NICKNAME", "nickname", None),
        ("IRC_USE_TLS", "use_tls", lambda v: v.strip().lower() not in _NO),
        ("IRC_CA_BUNDLE", "ca_bundle", os.path.expanduser),
        ("IRC_ALLOW_INVALID_SSL", "allow_invalid_ssl", lambda v: v.strip().lower() in _YES),
        ("IRC_SERVER_PASSWORD", "server_password", None), ("IRC_NICKSERV_PASSWORD", "nickserv_password", None),
    ), home_env="IRC_HOME_CHANNEL", home_default=channel)
    return {"server": server, "channel": channel, **seed}



def _strip_irc_control_chars(text: str) -> str:
    """Neutralise CR/LF (IRC command injection vector) and the protocol-illegal NUL byte."""
    return text.replace("\r", " ").replace("\n", " ").replace("\x00", "")


def _is_irc_channel(target: str) -> bool:
    return bool(target) and target[0] in "#&+!"


def _is_own_channel(name: str, configured: str) -> bool:
    """Whether ``name`` is one of the comma-separated channels in ``IRC_CHANNEL`` (keys may follow a space)."""
    return name.lower() in {c.strip().lower() for c in configured.split(" ")[0].split(",")}


def _sa_error(detail: str) -> dict[str, Any]:
    return send_error(f"IRC standalone send: {detail}")


class _StandaloneConn:
    """Raw line I/O for ``_standalone_send``; ``pump`` answers PINGs while waiting for a numeric."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self.reader, self.writer = reader, writer
        self._loop = asyncio.get_running_loop()

    async def raw(self, line: str) -> None:
        self.writer.write(_encode_line(line))
        await self.writer.drain()

    async def pump(self, timeout: float, on_msg):
        """Feed commands to ``on_msg`` until it returns non-None; None on timeout, ``_EOF`` on close."""
        deadline = self._loop.time() + timeout
        while (remaining := deadline - self._loop.time()) > 0:
            try:
                raw_line = await asyncio.wait_for(self.reader.readuntil(b"\r\n"), timeout=remaining)
            except TimeoutError:
                return None
            except asyncio.IncompleteReadError:
                return _EOF
            msg = _parse_irc_message(raw_line.decode("utf-8", errors="replace").rstrip("\r\n"))
            if msg["command"] == "PING":
                await self.raw(f"PONG :{msg['params'][0] if msg['params'] else ''}")
            elif (result := await on_msg(msg["command"], msg["params"])) is not None:
                return result
        return None

    async def close(self) -> None:
        with contextlib.suppress(Exception):
            self.writer.close()
            await asyncio.wait_for(self.writer.wait_closed(), timeout=5.0)


async def _sa_register(conn: _StandaloneConn, nick_base: str, server_password: str,
                       sasl: Optional[tuple[str, str]] = None) -> Optional[dict[str, Any]]:
    """PASS/NICK/USER and wait for 001, retrying nick collisions; returns an error dict or None on success."""
    nick_attempts = 0
    standalone_nick = f"{nick_base}-cron"[:30]

    async def _on_registration(cmd: str, params: list):
        nonlocal nick_attempts, standalone_nick
        if sasl and (lines := _sasl_step(cmd, params, *sasl)):
            if cmd in _SASL_FAIL:
                return _sa_error(f"SASL login as {sasl[0]} failed ({cmd})")
            for line in lines:
                await conn.raw(line)
        elif cmd in {"432", "433"}:
            nick_attempts += 1
            if nick_attempts > 5:
                return _sa_error("too many nick collisions")
            # Build from the stable base, not the mutated nick, so the suffix stays bounded.
            standalone_nick = f"{nick_base}-cron-{nick_attempts}"[:30]
            await conn.raw(f"NICK {standalone_nick}")
        elif cmd in _LOGIN_REFUSED:
            return _sa_error(f"server rejected client ({cmd})")
        return True if cmd == "001" else None
    if server_password:
        await conn.raw(f"PASS {_strip_irc_control_chars(server_password)}")
    if sasl:
        await conn.raw("CAP REQ :sasl")
    await conn.raw(f"NICK {standalone_nick}")
    await conn.raw(f"USER {standalone_nick} 0 * :Hermes Agent (cron)")
    registered = await conn.pump(15.0, _on_registration)
    if registered is None:
        return _sa_error("registration timeout (no RPL_WELCOME)")
    if registered is _EOF:
        return _sa_error("server closed connection during registration")
    return None if registered is True else registered


async def _sa_join(conn: _StandaloneConn, target: str) -> Optional[dict[str, Any]]:
    """JOIN a channel target (+n channels drop PRIVMSG from non-members); error dict only on explicit rejection."""
    async def _on_join(cmd: str, _params: list):
        if cmd in _JOIN_REFUSED:
            return _sa_error(f"JOIN {target} rejected ({cmd})")
        return True if cmd in {"366", "JOIN"} else None
    await conn.raw(f"JOIN {target}")
    # No JOIN ack within 5s (or EOF): proceed anyway, the server may still deliver.
    joined = await conn.pump(5.0, _on_join)
    return joined if isinstance(joined, dict) else None


async def _standalone_send(pconfig, chat_id: str, message: str, *, thread_id: Optional[str] = None,
                           media_files: Optional[list[str]] = None, force_document: bool = False) -> dict[str, Any]:
    """Open an ephemeral IRC connection, send a PRIVMSG, and quit (out-of-process cron delivery via
    ``send_message_tool``). Uses a distinct ``-cron`` nick so it never collides with the live gateway adapter.
    ``thread_id``/``media_files`` are accepted for signature parity only."""
    extra = getattr(pconfig, "extra", {}) or {}
    server, channel = _server_channel(pconfig)
    if not server or not channel:
        return _sa_error("IRC_SERVER and IRC_CHANNEL must be configured")
    use_tls = _use_tls(extra)
    port_value = _env_or_extra(extra, "IRC_PORT", "port", _default_port(use_tls))
    try:
        port = int(port_value)
    except (TypeError, ValueError):
        return _sa_error(f"invalid port {port_value!r}")
    # Reject control characters in chat_id to block IRC command injection.
    target = chat_id or channel
    if any(ch in target for ch in ("\r", "\n", "\x00", " ")):
        return _sa_error("chat_id contains illegal IRC characters")
    # Cap the base to 24 chars so collision retries stay within the 30-char NICKLEN most networks enforce.
    nick_base = _env_or_extra(extra, "IRC_NICKNAME", "nickname", "hermes-bot").rstrip("_0123456789-")[:24] or "hermes-bot"
    plain = IRCAdapter._strip_markdown(message)
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(
                server, port,
                ssl=_ssl_ctx(use_tls, ca_bundle=_ca_bundle(extra), allow_invalid_ssl=_allow_invalid_ssl(extra))),
            timeout=15.0)
    except asyncio.CancelledError:
        raise
    except Exception as e:
        return send_error(f"IRC standalone connect failed: {e}")
    conn = _StandaloneConn(reader, writer)
    sasl = None
    if sasl_password := _env_or_extra(extra, "IRC_SASL_PASSWORD", "sasl_password"):
        nickname = _env_or_extra(extra, "IRC_NICKNAME", "nickname", "hermes-bot")
        sasl = (_env_or_extra(extra, "IRC_SASL_USERNAME", "sasl_username") or nickname, sasl_password)
    try:
        server_password = _env_or_extra(extra, "IRC_SERVER_PASSWORD", "server_password")
        if error := await _sa_register(conn, nick_base, server_password, sasl):
            return error
        if nickserv_password := _env_or_extra(extra, "IRC_NICKSERV_PASSWORD", "nickserv_password"):
            await conn.raw(f"PRIVMSG NickServ :IDENTIFY {_strip_irc_control_chars(nickserv_password)}")
            await asyncio.sleep(2)
        # JOIN before PRIVMSG; never JOIN bare nicks (DM target) or server queries.
        if _is_irc_channel(target) and (error := await _sa_join(conn, target)):
            return error
        # Bytes-aware per-line splitting (same algorithm as IRCAdapter._split_message),
        # with control-character stripping per line to block CRLF injection from content.
        paragraphs = [q for q in (_strip_irc_control_chars(p).rstrip() for p in plain.split("\n")) if q]
        lines = _split_lines(paragraphs, _privmsg_budget(target))
        for line in lines:
            await conn.raw(f"PRIVMSG {target} :{line}")
            await asyncio.sleep(0.3)
        if not lines:
            return _sa_error("empty message after stripping")
        await conn.raw("QUIT :" + t("standalone_quit"))
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(reader.read(1024), timeout=2.0)
        return {"success": True, "message_id": _ms_id()}
    except asyncio.CancelledError:
        raise
    except Exception as e:
        logger.debug("IRC standalone send raised", exc_info=True)
        return send_error(f"IRC standalone send failed: {e}")
    finally:
        await conn.close()
