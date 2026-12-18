"""Backend for the Desktop "Teach a task" page: ``/api/plugins/workflow-record/...``.

Routes (all JSON):

* ``GET  /tabs``    the connected browser's open tabs, or ``{"error": ...}`` when no browser answers
* ``POST /start``   ``{"tab": "<id>"}`` attach the recorder to that one tab
* ``GET  /status``  ``{"id", "rev", "instance", "state", ...}``: ``idle`` / ``starting`` / ``recording`` (tab + live
  step count) / ``stopping`` / ``preview`` (every field the file will hold). ``rev`` grows with every change
  inside one backend ``instance``, so a client can drop a response older than one it already applied
* ``POST /stop``    ``{"recording": id}`` stop recording; the masked recording is held in memory as a preview
* ``POST /discard`` ``{"recording": id}`` drop the recording or preview: nothing is written and nothing is sent
* ``POST /review`` same body as ``/save``: the preview exactly as ``/save`` would write it with those
  choices (every URL, selector, label and the file name through the saver's scrubber); writes nothing
* ``POST /sample`` same body as ``/review`` plus ``"sample"`` (a saved copy of the starting page's
  HTML) and ``"expect"`` (text the page must show): checks every step against that page read-only,
  each ``simulated`` / ``skipped`` / ``failed``, and whether the draft is ``verified``. Loads, clicks,
  types and submits nothing and writes nothing; ``/save`` records the verdict as ``sample_check``
* ``POST /save``    ``{"recording": id, "slug"?, "redact"?: [step index...], "hide"?: ["url" | "name" |
  "<i>.url|selector|text"...]}`` write it with those values hidden (and scrubbed from every other saved field);
  returns the path and the ``/learn`` line the Desktop page offers to send

``stop``/``discard``/``save`` act only on the recording they name (409 ``stale`` otherwise), so a window still
showing an older recording never stops, drops or saves the one that replaced it.

A recording belongs to the profile whose request started it (the home core binds for the request,
``?profile=`` on a shared gateway included). Requests running as any other profile get ``/status`` as
``idle`` with ``elsewhere: true`` and nothing of the recording, and 409 ``other_profile`` from
``/start``, ``/stop``, ``/discard`` and ``/save``. ``/status`` and ``/save`` name the owning ``profile``
so the Desktop hands the saved line to that agent.

Imported by core as a standalone module, so the plugin's own modules are loaded from the
package directory above this file.
"""

from __future__ import annotations

import asyncio
import importlib
import importlib.util
import sys
from pathlib import Path
from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

_PACKAGE = "workflow_record_plugin"


def _plugin():
    if _PACKAGE not in sys.modules:
        root = Path(__file__).resolve().parents[1]
        spec = importlib.util.spec_from_file_location(
            _PACKAGE, root / "__init__.py", submodule_search_locations=[str(root)])
        module = importlib.util.module_from_spec(spec)
        sys.modules[_PACKAGE] = module
        spec.loader.exec_module(module)
    return importlib.import_module(f"{_PACKAGE}.cdp"), importlib.import_module(f"{_PACKAGE}.session")


router = APIRouter()


class StartBody(BaseModel):
    tab: str = Field(min_length=1, max_length=200)


class RecordingBody(BaseModel):
    recording: str = Field(default="", max_length=64)


class SaveBody(RecordingBody):
    slug: str = Field(default="", max_length=80)
    redact: List[int] = Field(default_factory=list, max_length=10_000)
    hide: List[str] = Field(default_factory=list, max_length=30_000)


class SampleBody(SaveBody):
    sample: str = Field(default="", max_length=2_000_000)
    expect: str = Field(default="", max_length=500)


def _refuse(exc: Exception) -> HTTPException:
    code = getattr(exc, "code", "failed")
    return HTTPException(status_code=409, detail={"code": code, "message": str(exc)})


@router.get("/tabs")
async def tabs() -> Dict[str, Any]:
    cdp, _ = _plugin()
    ws_url, source, error = await asyncio.to_thread(cdp.resolve_endpoint, None)
    if not ws_url:
        return {"tabs": [], "source": source, "error": error}
    try:
        return {"tabs": await cdp.list_tabs(ws_url), "source": source, "error": ""}
    except Exception as exc:  # noqa: BLE001 - any failure means "no browser to record"; shown to the user
        return {"tabs": [], "source": source, "error": str(exc)}


@router.get("/status")
async def status() -> Dict[str, Any]:
    _, session = _plugin()
    return session.SESSION.status()


@router.post("/start")
async def start(body: StartBody) -> Dict[str, Any]:
    cdp, session = _plugin()
    ws_url, _source, error = await asyncio.to_thread(cdp.resolve_endpoint, None)
    if not ws_url:
        raise HTTPException(status_code=409, detail={"code": "no_browser", "message": error})
    try:
        return await asyncio.to_thread(session.SESSION.start, ws_url, body.tab, cdp.record_over_cdp)
    except session.SessionError as exc:
        raise _refuse(exc) from exc


@router.post("/stop")
async def stop(body: RecordingBody) -> Dict[str, Any]:
    _, session = _plugin()
    try:
        return await asyncio.to_thread(session.SESSION.stop, body.recording)
    except session.SessionError as exc:
        raise _refuse(exc) from exc


@router.post("/discard")
async def discard(body: RecordingBody) -> Dict[str, Any]:
    _, session = _plugin()
    try:
        return await asyncio.to_thread(session.SESSION.discard, body.recording)
    except session.SessionError as exc:
        raise _refuse(exc) from exc


@router.post("/review")
async def review(body: SaveBody) -> Dict[str, Any]:
    _, session = _plugin()
    try:
        return await asyncio.to_thread(session.SESSION.review, body.recording, body.slug, body.redact, body.hide)
    except session.SessionError as exc:
        raise _refuse(exc) from exc


@router.post("/sample")
async def sample(body: SampleBody) -> Dict[str, Any]:
    _, session = _plugin()
    try:
        return await asyncio.to_thread(session.SESSION.sample, body.recording, body.slug, body.redact, body.hide,
                                       body.sample, body.expect)
    except session.SessionError as exc:
        raise _refuse(exc) from exc


@router.post("/save")
async def save(body: SaveBody) -> Dict[str, Any]:
    _, session = _plugin()
    try:
        return await asyncio.to_thread(session.SESSION.save, body.recording, body.slug, body.redact, body.hide)
    except session.SessionError as exc:
        raise _refuse(exc) from exc
