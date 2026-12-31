"""WeCom callback-mode adapter (self-built apps): decrypt POSTed XML, queue for the agent, ack at once;
reply later via proactive ``message/send``. Multiple apps are scoped by ``corp_id:user_id``."""

from __future__ import annotations

import asyncio
import logging
import socket as _socket
import time
from pathlib import Path
from typing import Any, Optional

# Untrusted pre-auth bodies are parsed with defusedxml (billion-laughs / XXE).
try:
    import defusedxml.ElementTree as ET
    DEFUSEDXML_AVAILABLE = True
except ImportError:
    ET = None  # type: ignore[assignment]
    DEFUSEDXML_AVAILABLE = False

try:
    from aiohttp import web
    AIOHTTP_AVAILABLE = True
except ImportError:
    web = None  # type: ignore[assignment]
    AIOHTTP_AVAILABLE = False

try:
    import httpx
    HTTPX_AVAILABLE = True
except ImportError:
    httpx = None  # type: ignore[assignment]
    HTTPX_AVAILABLE = False

from gateway.config import Platform, PlatformConfig
from gateway.platforms.base import BasePlatformAdapter, SendResult
from gateway.platforms.event import MessageEvent, MessageType
from gateway.platforms.helpers import MessageDeduplicator, send_chunks
from .wecom_crypto import WXBizMsgCrypt, WeComCryptoError

logger = logging.getLogger("plugins.platforms.wecom.callback_adapter")

PLATFORM_NAME = "wecom_callback"
DEFAULT_HOST = None  # dual-stack bind ("0.0.0.0" broke IPv6-only); pin via extra.host
DEFAULT_PORT = 8645
DEFAULT_PATH = "/wecom/callback"
_MAX_BODY = 65_536  # pre-auth body cap: callbacks are small encrypted XML envelopes
ACCESS_TOKEN_TTL_SECONDS = 7200
MESSAGE_DEDUP_TTL_SECONDS = 300
_SEND_URL = "https://qyapi.weixin.qq.com/cgi-bin/message/send?access_token="
_UPLOAD_URL = "https://qyapi.weixin.qq.com/cgi-bin/media/upload?access_token="
# Limits of the temporary-media API (path/90253); anything else goes out as a plain file.
_NATIVE_MEDIA_KINDS = {".jpg": "image", ".jpeg": "image", ".png": "image", ".mp4": "video"}
_NATIVE_MEDIA_MAX_BYTES, _FILE_MAX_BYTES = 10 * 1024 * 1024, 20 * 1024 * 1024
_UPLOAD_TIMEOUT_SECONDS = 120.0
_TOKEN_URL = "https://qyapi.weixin.qq.com/cgi-bin/gettoken"


def _utf8_len(text: str) -> int:
    return len(text.encode("utf-8"))


def check_wecom_callback_requirements() -> bool:
    """PASSIVE probe (registry ``check_fn``) — must never install anything."""
    return AIOHTTP_AVAILABLE and HTTPX_AVAILABLE and DEFUSEDXML_AVAILABLE


def ensure_wecom_callback_requirements() -> bool:
    """``ensure_deps_fn``: re-import ``defusedxml`` and rebind the module globals.

    The plugin's own ``pyproject.toml`` lists ``defusedxml``, so ``hermes plugins install`` brings it; this
    picks it up when it landed after this module was first imported (core's lazy ``wecom`` extra is gone).
    """
    global ET, DEFUSEDXML_AVAILABLE
    if check_wecom_callback_requirements():
        return True
    try:
        import defusedxml.ElementTree as _ET
    except ImportError:
        logger.warning("[WecomCallback] defusedxml is missing; reinstall the plugin: hermes plugins install wecom --force")
        return False
    ET, DEFUSEDXML_AVAILABLE = _ET, True
    return check_wecom_callback_requirements()


def _ack():
    return web.Response(text="success", content_type="text/plain")


class WecomCallbackAdapter(BasePlatformAdapter):
    # Answers /p/<profile>/... on the default listener for a served secondary (shared_ingress).
    serves_profile_prefix: bool = True
    # message/send keeps only the first 2048 BYTES of text.content and drops the rest silently.
    MAX_MESSAGE_LENGTH = 2048
    splits_long_messages = True  # send() chunks via truncate_message(MAX_MESSAGE_LENGTH, _utf8_len)
    def __init__(self, config: PlatformConfig):
        super().__init__(config, Platform(PLATFORM_NAME))
        extra = config.extra or {}
        _raw_host = extra.get("host") or DEFAULT_HOST
        self._host = str(_raw_host) if _raw_host else None
        self._port = int(extra.get("port") or DEFAULT_PORT)
        self._path = str(extra.get("path") or DEFAULT_PATH)
        self._apps: list[dict[str, Any]] = self._normalize_apps(extra)
        self._runner = self._site = self._app = self._http_client = self._poll_task = None
        self._message_queue: asyncio.Queue[MessageEvent] = asyncio.Queue()
        self._dedup = MessageDeduplicator(ttl_seconds=MESSAGE_DEDUP_TTL_SECONDS)
        self._user_app_map: dict[str, str] = {}
        self._access_tokens: dict[str, dict[str, Any]] = {}

    @staticmethod
    def _user_app_key(corp_id: str, user_id: str) -> str:
        return f"{corp_id}:{user_id}" if corp_id else user_id

    @staticmethod
    def _normalize_apps(extra: dict[str, Any]) -> list[dict[str, Any]]:
        apps = extra.get("apps")
        if isinstance(apps, list) and apps:
            return [dict(app) for app in apps if isinstance(app, dict)]
        if extra.get("corp_id"):
            return [{"name": extra.get("name") or "default", "corp_id": extra.get("corp_id", ""), "corp_secret": extra.get("corp_secret", ""),
                     "agent_id": str(extra.get("agent_id", "")), "token": extra.get("token", ""), "encoding_aes_key": extra.get("encoding_aes_key", "")}]
        return []

    async def connect(self, *, is_reconnect: bool = False) -> bool:
        del is_reconnect  # kwarg MUST exist (GatewayRunner passes it) even though unused
        if not self._apps:
            logger.warning("[WecomCallback] No callback apps configured")
            return False
        if not check_wecom_callback_requirements():
            logger.warning("[WecomCallback] aiohttp/httpx not installed")
            return False
        from gateway.platforms.shared_ingress import bind_listener, shared_ingress_profile
        if not shared_ingress_profile(self):
            try:  # quick port-in-use check
                with _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM) as sock:
                    sock.settimeout(1)
                    sock.connect(("127.0.0.1", self._port))
                logger.error("[WecomCallback] Port %d already in use", self._port)
                return False
            except (ConnectionRefusedError, OSError):
                pass
        try:
            # Tighter keepalive so idle CLOSE_WAIT drains promptly (#18451).
            from gateway.platforms._http_client_limits import platform_httpx_limits
            self._http_client = httpx.AsyncClient(timeout=20.0, limits=platform_httpx_limits())
            # client_max_size → 413 before our handler / any signature work runs.
            self._app = web.Application(client_max_size=_MAX_BODY)
            self._app.router.add_get("/health", self._handle_health)
            self._app.router.add_get(self._path, self._handle_verify)
            self._app.router.add_post(self._path, self._handle_callback)
            # Shared-listener mode (multiplex secondary): no bind; served at /p/<profile>/<path>.
            self._runner = await bind_listener(self, self._app, self._host, self._port, self._path)
            self._poll_task = asyncio.create_task(self._poll_loop())
            self._mark_connected()
            if self._runner is not None:
                logger.info("[WecomCallback] HTTP server listening on %s:%s%s", self._host, self._port, self._path)
            for app in self._apps:
                try:
                    await self._refresh_access_token(app)
                except Exception as exc:
                    logger.warning("[WecomCallback] Initial token refresh failed for app '%s': %s", app.get("name", "default"), exc)
            return True
        except Exception:
            await self._cleanup()
            logger.exception("[WecomCallback] Failed to start")
            return False

    async def disconnect(self) -> None:
        self._running = False
        if self._poll_task:
            self._poll_task.cancel()
            try:
                await self._poll_task
            except asyncio.CancelledError:
                pass
            self._poll_task = None
        await self._cleanup()
        self._mark_disconnected()
        logger.info("[WecomCallback] Disconnected")

    async def _cleanup(self) -> None:
        self._site = None
        if self._runner:
            await self._runner.cleanup()
        self._runner = self._app = None
        if self._http_client:
            await self._http_client.aclose()
        self._http_client = None

    async def send(self, chat_id: str, content: str, reply_to: Optional[str] = None, metadata: Optional[dict[str, Any]] = None) -> SendResult:
        """One text message per MAX_MESSAGE_LENGTH-byte chunk; stops at the first failure."""
        app = self._resolve_app_for_chat(chat_id)
        chunks = self.truncate_message(content, self.MAX_MESSAGE_LENGTH, len_fn=_utf8_len)
        return await send_chunks(chunks, lambda chunk: self._send_text(app, chat_id, chunk))

    async def _send_text(self, app: dict[str, Any], chat_id: str, content: str) -> SendResult:
        return await self._send_payload(app, chat_id, "text", {"content": content})

    async def _send_payload(self, app: Optional[dict[str, Any]], chat_id: str, msgtype: str, body: dict[str, Any]) -> SendResult:
        if app is None:
            return self._unknown_company(chat_id)
        try:
            agent_id = int(str(app.get("agent_id") or 0))
        except ValueError:
            return SendResult(success=False, error=f"WeCom agent ID must be a number, got {app.get('agent_id')!r}")
        payload = {"touser": chat_id.split(":", 1)[-1], "msgtype": msgtype, "agentid": agent_id, msgtype: body, "safe": 0}
        return await self._post_with_token(app, _SEND_URL, "", json=payload)

    async def _post_with_token(self, app: dict[str, Any], url: str, query: str, **request: Any) -> SendResult:
        """POST to a WeCom API, once more with a fresh token when the cached one was rejected."""
        try:
            for _attempt in range(2):
                token = await self._get_access_token(app)
                resp = await self._http_client.post(f"{url}{token}{query}", **request)
                data = resp.json()
                errcode = data.get("errcode")
                if errcode in {40001, 42001} and _attempt == 0:  # token rejected — evict so the retry fetches a fresh one
                    logger.warning("[WecomCallback] Token rejected for app '%s' (errcode=%s), refreshing", app.get("name", "default"), errcode)
                    self._access_tokens.pop(app["name"], None)
                    continue
                return SendResult(success=True, message_id=str(data.get("msgid", "")), raw_response=data) if errcode == 0 else SendResult(success=False, error=str(data))
            return SendResult(success=False, error="send failed after token refresh")
        except Exception as exc:
            return SendResult(success=False, error=str(exc) or type(exc).__name__)

    @staticmethod
    def _unknown_company(chat_id: str) -> SendResult:
        return SendResult(success=False, error=f"No WeCom app is configured for company {chat_id.partition(':')[0]}; nothing was sent")

    async def _send_file(self, chat_id: str, path: str, caption: Optional[str], *, native: bool, file_name: Optional[str] = None) -> SendResult:
        """Upload a local file as temporary media, send it by ``media_id``, then the caption as text."""
        app, name = self._resolve_app_for_chat(chat_id), file_name or Path(path).name
        if app is None:
            return self._unknown_company(chat_id)
        try:
            data = await asyncio.to_thread(Path(path).read_bytes)
        except OSError as exc:
            return SendResult(success=False, error=f"Cannot read {name}: {exc.strerror or type(exc).__name__}")
        if len(data) > _FILE_MAX_BYTES:
            return SendResult(success=False, error=f"{name} is larger than WeCom's 20 MB limit")
        kind = _NATIVE_MEDIA_KINDS.get(Path(name).suffix.lower(), "file") if native and len(data) <= _NATIVE_MEDIA_MAX_BYTES else "file"
        result = await self._post_with_token(app, _UPLOAD_URL, f"&type={kind}", files={"media": (name, data)}, timeout=_UPLOAD_TIMEOUT_SECONDS)
        if result.success:
            result = await self._send_payload(app, chat_id, kind, {"media_id": result.raw_response.get("media_id")})
        if result.success and caption and not (sent := await self.send(chat_id, caption)).success:
            logger.warning("[WecomCallback] The caption of %s was not sent: %s", name, sent.error)
        return result

    async def send_image_file(self, chat_id: str, image_path: str, caption: Optional[str] = None, **kwargs) -> SendResult:
        return await self._send_file(chat_id, image_path, caption, native=True)

    async def send_video(self, chat_id: str, video_path: str, caption: Optional[str] = None, **kwargs) -> SendResult:
        return await self._send_file(chat_id, video_path, caption, native=True)

    async def send_voice(self, chat_id: str, audio_path: str, caption: Optional[str] = None, **kwargs) -> SendResult:
        return await self._send_file(chat_id, audio_path, caption, native=False)

    async def send_document(self, chat_id: str, file_path: str, caption: Optional[str] = None, file_name: Optional[str] = None, **kwargs) -> SendResult:
        return await self._send_file(chat_id, file_path, caption, native=False, file_name=file_name)

    def _resolve_app_for_chat(self, chat_id: str) -> Optional[dict[str, Any]]:
        """The app that serves *chat_id*; None when it names a company that is not configured (any more): user IDs
        repeat between companies, so another app could reach a different person."""
        app_name = self._user_app_map.get(chat_id)
        if not app_name and ":" not in chat_id:  # legacy bare user_id — unique match only
            matching = [k for k in self._user_app_map if k.endswith(f":{chat_id}")]
            app_name = self._user_app_map.get(matching[0]) if len(matching) == 1 else app_name
        # A process that never received a message (cron, `hermes send`) still knows the corp from the chat id.
        corp_id = chat_id.partition(":")[0] if ":" in chat_id else ""
        if app := self._get_app_by_name(app_name):
            return app
        return next((a for a in self._apps if corp_id in (a.get("corp_id"), a.get("name"))), None) if corp_id else self._apps[0]

    async def get_chat_info(self, chat_id: str) -> dict[str, Any]:
        return {"name": chat_id, "type": "dm"}

    async def _handle_health(self, request: web.Request) -> web.Response:
        return web.json_response({"status": "ok", "platform": "wecom_callback"})

    async def _handle_verify(self, request: web.Request) -> web.Response:
        """GET endpoint — WeCom URL verification handshake."""
        msg_signature, timestamp, nonce = self._signature_params(request)
        echostr = request.query.get("echostr", "")
        for app in self._apps:
            try:
                plain = self._crypt_for_app(app).verify_url(msg_signature, timestamp, nonce, echostr)
                return web.Response(text=plain, content_type="text/plain")
            except Exception:
                continue
        return web.Response(status=403, text="signature verification failed")

    async def _handle_callback(self, request: web.Request) -> web.Response:
        """POST endpoint — receive an encrypted message callback."""
        msg_signature, timestamp, nonce = self._signature_params(request)
        body_bytes = await request.read()  # explicit guard in addition to client_max_size
        if len(body_bytes) > _MAX_BODY:
            logger.warning("[WecomCallback] Payload too large (%d bytes) — rejected", len(body_bytes))
            return web.Response(status=413, text="payload too large")
        body = body_bytes.decode("utf-8", errors="replace")
        for app in self._apps:
            try:
                event = self._build_event(app, self._decrypt_request(app, body, msg_signature, timestamp, nonce))
                if event is not None:
                    # WeCom retries callbacks on timeout → duplicate inbound messages.
                    if event.message_id and self._dedup.is_duplicate(event.message_id):
                        logger.debug("[WecomCallback] Duplicate MsgId %s, skipping", event.message_id)
                        return _ack()
                    if event.source and event.source.user_id:
                        self._user_app_map[self._user_app_key(str(app.get("corp_id") or ""), event.source.user_id)] = app["name"]
                        self._user_app_map[event.source.chat_id] = app["name"]  # replies go to this ID
                    await self._message_queue.put(event)
                return _ack()  # ack immediately — the reply arrives later via proactive message/send
            except WeComCryptoError:
                continue
            except Exception:
                logger.exception("[WecomCallback] Error handling message")
                break
        return web.Response(status=400, text="invalid callback payload")

    @staticmethod
    def _signature_params(request: web.Request):
        return tuple(request.query.get(k, "") for k in ("msg_signature", "timestamp", "nonce"))

    async def _poll_loop(self) -> None:
        while True:
            event = await self._message_queue.get()
            try:
                task = asyncio.create_task(self.handle_message(event))
                self._background_tasks.add(task)
                task.add_done_callback(self._background_tasks.discard)
            except Exception:
                logger.exception("[WecomCallback] Failed to enqueue event")

    def _decrypt_request(self, app: dict[str, Any], body: str, msg_signature: str, timestamp: str, nonce: str) -> str:
        encrypt = ET.fromstring(body).findtext("Encrypt", default="")
        return self._crypt_for_app(app).decrypt(msg_signature, timestamp, nonce, encrypt).decode("utf-8")

    def _build_event(self, app: dict[str, Any], xml_text: str) -> Optional[MessageEvent]:
        root = ET.fromstring(xml_text)
        msg_type = (root.findtext("MsgType") or "").lower()
        # Lifecycle events (enter_agent/subscribe) and non-text types are silently acknowledged.
        if msg_type not in {"text", "event"} or (msg_type == "event" and (root.findtext("Event") or "").lower() in {"enter_agent", "subscribe"}):
            return None
        user_id = root.findtext("FromUserName", default="")
        corp_id = root.findtext("ToUserName", default=app.get("corp_id", ""))
        content = root.findtext("Content", default="").strip() or ("/start" if msg_type == "event" else "")
        msg_id = root.findtext("MsgId") or f"{user_id}:{root.findtext('CreateTime', default='0')}"
        source = self.build_source(chat_id=self._user_app_key(corp_id, user_id), chat_name=user_id, chat_type="dm", user_id=user_id, user_name=user_id)
        return MessageEvent(text=content, message_type=MessageType.TEXT, source=source, raw_message=xml_text, message_id=msg_id)

    def _crypt_for_app(self, app: dict[str, Any]) -> WXBizMsgCrypt:
        return WXBizMsgCrypt(token=str(app.get("token") or ""), encoding_aes_key=str(app.get("encoding_aes_key") or ""), receive_id=str(app.get("corp_id") or ""))

    def _get_app_by_name(self, name: Optional[str]) -> Optional[dict[str, Any]]:
        return next((app for app in self._apps if app.get("name") == name), None) if name else None

    async def _get_access_token(self, app: dict[str, Any]) -> str:
        cached = self._access_tokens.get(app["name"])
        return cached["token"] if cached and cached.get("expires_at", 0) > time.time() + 60 else await self._refresh_access_token(app)

    async def _refresh_access_token(self, app: dict[str, Any]) -> str:
        resp = await self._http_client.get(_TOKEN_URL, params={"corpid": app.get("corp_id"), "corpsecret": app.get("corp_secret")})
        data = resp.json()
        if data.get("errcode") != 0:
            raise RuntimeError(f"WeCom token refresh failed: {data}")
        token = data["access_token"]
        expires_in = int(data.get("expires_in", ACCESS_TOKEN_TTL_SECONDS))
        self._access_tokens[app["name"]] = {"token": token, "expires_at": time.time() + expires_in}
        logger.info("[WecomCallback] Token refreshed for app '%s' (corp=%s), expires in %ss", app.get("name", "default"), app.get("corp_id", ""), expires_in)
        return token


async def standalone_callback_send(pconfig, chat_id, message, *, thread_id=None, media_files=None, force_document=False):
    """Deliver from a process without the gateway (cron, ``hermes send``). ``message/send`` is a plain HTTPS
    call, so this neither binds the callback port nor disturbs a running gateway."""
    from gateway.platforms._shared import send_error
    if not check_wecom_callback_requirements():
        return send_error("WeCom callback requirements not met: reinstall the plugin (hermes plugins install wecom --force)")
    adapter = WecomCallbackAdapter(pconfig)
    if not adapter._apps:
        return send_error("WeCom callback: no app configured")
    result = None
    async with httpx.AsyncClient(timeout=20.0) as adapter._http_client:
        if (message or "").strip():
            result = await adapter.send(chat_id, message)
        for path, _is_voice in media_files or ():
            if result is not None and not result.success:
                break
            result = await adapter._send_file(chat_id, path, None, native=not force_document)
    if result is None:
        return send_error("WeCom callback send failed: no deliverable text or media")
    if not result.success:
        return send_error(f"WeCom callback send failed: {result.error}")
    return {"success": True, "platform": PLATFORM_NAME, "chat_id": chat_id, "message_id": result.message_id}
