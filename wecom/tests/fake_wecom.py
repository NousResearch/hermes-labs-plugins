"""A local stand-in for WeCom's ``openws`` gateway, speaking the documented long-connection protocol
(https://developer.work.weixin.qq.com/document/path/101463) to the real adapter over a real socket."""

import asyncio
import json
import time

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer


class FakeWeCom:
    """One live connection per bot: a new subscribe sends ``disconnected_event`` to the old one and closes it."""

    def __init__(self):
        self.current = None  # the subscribed websocket
        self.subscribed_at = []  # one entry per accepted subscribe
        self.delivered = []  # (chat id or None for a passive reply, msgtype, markdown text or media id)
        self.drop_subscription = False  # answer 846609 while the socket (and its pings) stay alive
        self.silent = False  # receive messages, never acknowledge them
        self.ack_subscribe = asyncio.Event()  # cleared: the subscribe acknowledgement is held back
        self.ack_subscribe.set()
        self.received, self.messages = asyncio.Event(), 0  # set / counted on every message frame, delivered or not
        self._req_ids = set()  # inbound req_ids that belong to the current connection

    async def start(self):
        app = web.Application()
        app.router.add_get("/", self._serve)
        self._server = TestServer(app)
        await self._server.start_server()
        return str(self._server.make_url("/")).replace("http", "ws", 1)

    async def close(self):
        self.ack_subscribe.set()
        await self._server.close()

    async def push_text(self, chat_id, text, *, req_id, group=False):
        self._req_ids.add(req_id)
        await self.current.send_json({"cmd": "aibot_msg_callback", "headers": {"req_id": req_id}, "body": {
            "msgid": f"m-{req_id}", "chattype": "group" if group else "single", "from": {"userid": "u1"},
            **({"chatid": chat_id} if group else {}), "msgtype": "text", "text": {"content": text}}})

    async def _serve(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        async for msg in ws:
            if msg.type != aiohttp.WSMsgType.TEXT:
                break
            frame = json.loads(msg.data)
            await self._answer(ws, frame["cmd"], frame["headers"]["req_id"], frame.get("body") or {})
        return ws

    async def _answer(self, ws, cmd, req_id, body):
        async def ack(errcode=0, errmsg="ok", **extra):
            await ws.send_json({"headers": {"req_id": req_id}, "errcode": errcode, "errmsg": errmsg, **extra})

        if cmd == "aibot_subscribe":
            await self.ack_subscribe.wait()
            old, self.current = self.current, ws
            self.subscribed_at.append(time.monotonic())
            self.drop_subscription = False
            self._req_ids.clear()
            if old is not None and not old.closed:
                await old.send_json({"cmd": "aibot_event_callback", "headers": {"req_id": "kick"}, "body": {
                    "msgid": "kick", "msgtype": "event", "event": {"eventtype": "disconnected_event"}}})
                await old.close()
            await ack()
        elif cmd == "ping":
            await ack()
        elif cmd == "aibot_upload_media_init":
            await (ack(846609, "aibot websocket not subscribed") if self.drop_subscription else ack(body={"upload_id": "up"}))
        elif cmd == "aibot_upload_media_chunk":
            await ack()
        elif cmd == "aibot_upload_media_finish":
            await ack(body={"type": "file", "media_id": "media-1"})
        else:
            self.received.set()
            self.messages += 1
            if self.silent:
                return
            if ws is not self.current or self.drop_subscription:
                await ack(846609, "aibot websocket not subscribed")
            elif cmd == "aibot_respond_msg" and req_id not in self._req_ids:
                await ack(846605, "invalid req_id")
            else:
                kind = body["msgtype"]
                self.delivered.append((body.get("chatid"), kind, body[kind].get("content") or body[kind].get("media_id")))
                await ack()
