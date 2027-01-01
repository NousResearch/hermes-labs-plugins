"""Messages Hermes starts itself (scheduled jobs, send_message, a reply after the session webhook expired).

They go through DingTalk's robot API, which names the recipient: a group by conversation ID, a person by staff ID.
A direct chat also has a ``cid...`` conversation ID but can only be written to by staff ID, so the plugin remembers
who is behind each chat it accepted a message from."""

import asyncio
import json
import logging
import mimetypes
import re
from pathlib import Path
from typing import Any

from gateway.channel_directory import lookup_channel_type
from gateway.platforms.helpers import strip_markdown
from hermes_constants import get_hermes_home
from utils.files import atomic_json_write, read_json_or_empty

logger = logging.getLogger(__name__)

ROBOT_API = "https://api.dingtalk.com/v1.0"
# Long enough that a chat *name* starting with "cid" still goes through the channel directory.
CONVERSATION_REF_RE = re.compile(r"\s*(cid[A-Za-z0-9+/]{16,}={0,2})\s*")
_UPLOAD_API = "https://oapi.dingtalk.com/media/upload"
MEDIA_LIMIT_BYTES = 20 * 1024 * 1024
# What DingTalk takes as a picture and as a file message (open.dingtalk.com: media upload, sampleImageMsg, sampleFile).
_IMAGE_TYPES = ("png", "jpg", "jpeg", "gif", "bmp")
_FILE_TYPES = ("xlsx", "pdf", "zip", "rar", "doc", "docx")
_NOT_DELIVERED = {"invalidStaffIdList": "unknown staff ID", "flowControlledStaffIdList": "rate limited",
                  "filteredStaffIdList": "filtered by DingTalk"}


class RobotRefused(Exception):
    """DingTalk (or the plugin, before asking) refused the message: nothing was sent."""


class KnownChats:
    """``chat_id -> {"type": "group"|"dm", "staff_id": ...}``, kept in the profile's home across restarts."""

    def __init__(self) -> None:
        self._path = get_hermes_home() / "dingtalk_chats.json"
        self._chats = read_json_or_empty(self._path)

    def get(self, chat_id: str) -> dict[str, str]:
        chat = self._chats.get(chat_id)
        if isinstance(chat, dict):
            return chat
        # Not written to the bot since this file exists: Hermes' own directory still knows the groups from before.
        return {"type": "group"} if lookup_channel_type("dingtalk", chat_id) == "group" else {}

    def remember(self, chat_id: str, *, is_group: bool, staff_id: str) -> None:
        # A group row never carries a person: a group message must not be able to end in someone's direct chat.
        chat = {"type": "group"} if is_group else {"type": "dm", "staff_id": staff_id or self.get(chat_id).get("staff_id", "")}
        if self._chats.get(chat_id) == chat:
            return
        self._chats[chat_id] = chat
        try:
            atomic_json_write(self._path, self._chats, mode=0o600)
        except OSError as e:
            logger.warning("DingTalk: could not save %s, unprompted messages may fail after a restart: %s", self._path.name, e)


def preview_title(text: str) -> str:
    """A markdown message's ``title``: DingTalk shows it in the chat list and in notifications, not in the message.
    So it is the first line with words in it, as plain text; "Hermes" when there is none (a picture on its own)."""
    plain = strip_markdown(re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text[:2000]))
    return next((line for raw in plain.splitlines() if (line := raw.strip(" \t>|*-+:"))), "Hermes")[:80]


def json_body(resp: Any) -> dict:
    """The JSON object DingTalk answered with, or ``{}``."""
    try:
        body = resp.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _refusal(resp: Any, body: dict) -> str:
    detail = ": ".join(str(body[k]) for k in ("code", "message") if body.get(k)) or str(resp.text)[:200]
    return f"HTTP {resp.status_code}, {detail}"


async def fetch_access_token(client: Any, client_id: str, client_secret: str) -> str:
    """App access token for a process without the stream client (which caches its own)."""
    resp = await client.post(f"{ROBOT_API}/oauth2/accessToken", json={"appKey": client_id, "appSecret": client_secret})
    body = json_body(resp)
    if not body.get("accessToken"):
        raise RobotRefused(f"DingTalk gave no access token ({_refusal(resp, body)}); check the Client ID and Client Secret")
    return str(body["accessToken"])


def _recipient(chat_id: str, chat: dict[str, str]) -> tuple[str, dict[str, Any], str]:
    """``(API path, recipient fields, hint for a refusal)`` for exactly *chat_id*; there is no second recipient."""
    hint = ""
    if chat.get("type") == "dm":
        if not (staff_id := chat.get("staff_id")):
            raise RobotRefused("DingTalk sent no staff ID for this direct chat, so Hermes can only reply to its messages")
        path, recipient = "oToMessages/batchSend", {"userIds": [staff_id]}
    elif chat.get("type") == "group" or chat_id.startswith("cid"):
        path, recipient = "groupMessages/send", {"openConversationId": chat_id}
        hint = ("; the app's robot must be in that group and allowed to send messages" if chat else
                "; if this is a direct chat, send the bot a message there once so Hermes learns who it is")
    else:  # not a conversation: a person's staff ID
        path, recipient = "oToMessages/batchSend", {"userIds": [chat_id]}
    return path, recipient, hint


async def robot_send(client: Any, token: str, robot_code: str, chat_id: str, chat: dict[str, str], text: str) -> str:
    """Send markdown *text* to exactly *chat_id* and return DingTalk's message key. Raises ``RobotRefused`` when
    DingTalk says no."""
    return await _robot_message(client, token, robot_code, chat_id, chat, "sampleMarkdown", {"title": preview_title(text), "text": text})


async def robot_send_file(client: Any, token: str, robot_code: str, chat_id: str, chat: dict[str, str], path: str,
                          name: str = "") -> str:
    """Upload a local picture or file and send it to exactly *chat_id*. Raises ``RobotRefused`` like ``robot_send``."""
    _recipient(chat_id, chat)  # a chat that cannot be reached gets nothing uploaded
    name = name or Path(path).name
    kind = Path(name).suffix.lstrip(".").lower()
    if kind not in _IMAGE_TYPES + _FILE_TYPES:
        raise RobotRefused(f"DingTalk does not take {name}: only {', '.join(_IMAGE_TYPES + _FILE_TYPES)}. Put it in a zip file")
    try:
        if (size := Path(path).stat().st_size) > MEDIA_LIMIT_BYTES:
            raise RobotRefused(f"{name} has {size / 1048576:.1f} MB; DingTalk takes at most 20 MB")
        data = await asyncio.to_thread(Path(path).read_bytes)
    except OSError as e:
        raise RobotRefused(f"cannot read {name}: {e.strerror}") from e
    resp = await client.post(
        _UPLOAD_API, params={"access_token": token, "type": "image" if kind in _IMAGE_TYPES else "file"}, timeout=120.0,
        files={"media": (name, data, mimetypes.guess_type(name)[0] or "application/octet-stream")})
    body = json_body(resp)
    if not (media_id := body.get("media_id")):
        raise RobotRefused(f"DingTalk did not take {name} (HTTP {resp.status_code}, {body.get('errcode')}: {body.get('errmsg')})")
    key, param = (("sampleImageMsg", {"photoURL": media_id}) if kind in _IMAGE_TYPES else
                  ("sampleFile", {"mediaId": media_id, "fileName": name, "fileType": kind}))
    return await _robot_message(client, token, robot_code, chat_id, chat, key, param)


async def _robot_message(client: Any, token: str, robot_code: str, chat_id: str, chat: dict[str, str], msg_key: str,
                         msg_param: dict[str, Any]) -> str:
    path, recipient, hint = _recipient(chat_id, chat)
    resp = await client.post(
        f"{ROBOT_API}/robot/{path}", headers={"x-acs-dingtalk-access-token": token}, timeout=15.0,
        json={"robotCode": robot_code, "msgKey": msg_key, "msgParam": json.dumps(msg_param, ensure_ascii=False), **recipient})
    body = json_body(resp)
    if resp.status_code >= 500:  # may have been sent: not a refusal, so nothing else is tried
        raise RuntimeError(f"DingTalk could not confirm the message to {chat_id} ({_refusal(resp, body)})")
    if resp.status_code >= 300 or body.get("code"):
        raise RobotRefused(f"DingTalk refused the message to {chat_id} ({_refusal(resp, body)}){hint}")
    for key, why in _NOT_DELIVERED.items():
        if body.get(key):
            raise RobotRefused(f"DingTalk did not deliver the message to {chat_id}: {why}")
    return str(body.get("processQueryKey") or "")
