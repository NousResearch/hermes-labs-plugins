"""A stand-in simplex-chat daemon: a real WebSocket server on 127.0.0.1 speaking the daemon's JSON envelope."""

import asyncio
import json


def composed_text(cmd: str) -> str:
    """The text of a ``/_send <target> json [...]`` command."""
    return json.loads(cmd.split(" json ", 1)[1])[0]["msgContent"]["text"]


class FakeDaemon:
    """``async with FakeDaemon() as daemon``. ``reply(cmd)`` returns the ``resp`` for a command, or None for silence;
    by default every ``/_send`` is accepted with a fresh itemId, as simplex-chat 6.4 and later do."""

    def __init__(self, reply=None):
        self.commands: list[str] = []
        self.clients: set = set()
        self.connections = 0
        self._reply = reply or self.accept
        self._items = 100

    def accept(self, cmd: str):
        if not cmd.startswith("/_send "):
            return None
        self._items += 1
        return {"type": "newChatItems", "chatItems": [{"chatItem": {"meta": {"itemId": self._items}}}]}

    async def __aenter__(self):
        from websockets.asyncio.server import serve
        self._server = await serve(self._serve, "127.0.0.1", 0)
        self.url = "ws://127.0.0.1:%d" % self._server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *_exc):
        self._server.close()
        await self._server.wait_closed()

    async def _serve(self, ws):
        self.connections += 1
        self.clients.add(ws)
        try:
            async for raw in ws:
                message = json.loads(raw)
                self.commands.append(message["cmd"])
                if (resp := self._reply(message["cmd"])) is not None:
                    await ws.send(json.dumps({"corrId": message["corrId"], "resp": resp}))
        finally:
            self.clients.discard(ws)

    async def emit(self, resp: dict) -> None:
        """An unsolicited event, sent to every connected client."""
        for ws in list(self.clients):
            await ws.send(json.dumps({"resp": resp}))

    async def saw(self, predicate, timeout: float = 5.0) -> str:
        """The first command matching ``predicate`` (a callable, or a prefix), within ``timeout``."""
        match = predicate if callable(predicate) else (lambda cmd: cmd.startswith(predicate))
        async with asyncio.timeout(timeout):
            while True:
                if (hit := next((cmd for cmd in self.commands if match(cmd)), None)) is not None:
                    return hit
                await asyncio.sleep(0.01)


async def wait_for(condition, timeout: float = 5.0) -> None:
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.01)
