"""Backend for the Market Desk page, mounted at ``/api/plugins/market-desk/``. One route per thing the page shows."""

from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException, Request

router = APIRouter()


def _load_desk():
    """``desk.py`` one folder up. Hermes imports this file on its own, without the plugin package around it."""
    name = "hermes_market_desk_shared"
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parents[1] / "desk.py")
    module = sys.modules[name] = importlib.util.module_from_spec(spec)  # fresh each time, so a plugin update takes effect
    spec.loader.exec_module(module)
    return module


desk = _load_desk()


def _run(work):
    try:
        return work()
    except desk.DeskError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.get("/status")
def status() -> dict:
    return desk.status()


@router.post("/settings")
def settings(body: dict = Body(...)) -> dict:
    return _run(lambda: desk.save_settings(email=body.get("email"), watchlist=body.get("watchlist")))


@router.post("/install")
def install() -> dict:
    desk.install_in_background()
    return desk.status()


@router.get("/board")
def board() -> dict:
    return desk.board()


@router.post("/board")
def save_board(body: dict = Body(...)) -> dict:
    return _run(lambda: desk.save_board(body.get("layout"), body.get("placed") or [], int(body.get("rev") or 0)))


# What the page may ask the worker for. Reads, plus keeping a query it ran and the text of a sourced answer.
_PAGE_OPS = frozenset({"markets", "news", "company", "search", "document", "library", "sql", "board",
                       "candles", "minis", "map", "months", "flow", "page", "answer"})


@router.post("/ask/{op}")
def ask(op: str, body: dict = Body(default={})):
    if op not in _PAGE_OPS:
        raise HTTPException(status_code=404, detail="unknown request")
    return _run(lambda: {"result": desk.call(op, **body)})


@router.post("/file")
async def file(request: Request, name: str = "") -> dict:
    """A file dropped on the page. Desktop may be on another computer, so the bytes travel, not a path."""
    from starlette.concurrency import run_in_threadpool

    form = await request.form()
    upload = next((v for v in form.values() if hasattr(v, "read")), None)
    if upload is None:
        raise HTTPException(status_code=400, detail="no file in the request")
    name = Path((upload.filename or name).replace("\\", "/")).name
    data = await upload.read(desk.MAX_FILE + 1)

    def work():
        with tempfile.TemporaryDirectory(dir=desk.data_dir()) as folder:
            path = os.path.join(folder, name or "file")
            Path(path).write_bytes(data)
            return desk.add_file(path)

    return await run_in_threadpool(_run, work)
