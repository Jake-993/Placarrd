"""HTTP endpoints for collections. The same router serves the web UI (/api) and
can be mounted on the public API too, so every action in the UI is in the API."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from pydantic import BaseModel

from . import collections, engine, store

router = APIRouter(prefix="/collections", tags=["Collections"])


def _main():
    from . import main  # late: main imports this module
    return main


def _save(cols: list[dict]) -> list[dict]:
    m = _main()
    cfg = store.load_config()
    cfg["collections"] = cols
    store.save_config(m._validate(cfg))
    return store.load_config()["collections"]


async def _body(request: Request) -> dict:
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(400, "Not valid JSON")
    if not isinstance(body, dict):
        raise HTTPException(400, "Send a collection object")
    return body


@router.get("", summary="List collections with their last sync on Silo")
def list_collections():
    st = collections.load_state()
    return [{**c, "status": st.get(c["id"], {})} for c in store.load_config().get("collections") or []]


@router.post("", status_code=201, summary="Add a collection")
async def add_collection(request: Request):
    body = await _body(request)
    cols = store.load_config().get("collections") or []
    body["id"] = str(body.get("id") or uuid.uuid4().hex[:8])
    if any(c["id"] == body["id"] for c in cols):
        raise HTTPException(409, "A collection with that id already exists")
    return next(c for c in _save(cols + [body]) if c["id"] == body["id"])


@router.get("/starters", summary="Ready-made collections to start from")
def starters():
    return collections.starters()


@router.get("/status", summary="Last sync of each collection, by id")
def status():
    return collections.load_state()


class PreviewReq(BaseModel):
    collection: dict


@router.post("/preview", summary="Titles a collection would hold today, without saving it")
def preview(req: PreviewReq):
    got = collections.pick(req.collection, _main()._plan())
    return {"count": len(got), "items": [{"content_id": r["content_id"], "title": r["title"], "year": r["year"],
                                          "kind": r["kind"]} for r in got[:200]]}


class SyncReq(BaseModel):
    dry: bool = False


def _start_sync(dry: bool, bg: BackgroundTasks) -> dict:
    if engine.RUN["running"]:
        raise HTTPException(409, "already running")
    _main()._cache.pop("plan", None)
    bg.add_task(engine.run_collections, dry)
    return {"ok": True, "status": "/api/run"}


@router.post("/sync", summary="Sync every collection to Silo now (dry: report only)")
def sync_all(bg: BackgroundTasks, req: SyncReq | None = None):
    return _start_sync(bool(req and req.dry), bg)


@router.get("/{cid}", summary="One collection")
def get_collection(cid: str):
    for c in list_collections():
        if c["id"] == cid:
            return c
    raise HTTPException(404, "No such collection")


async def _update(cid: str, request: Request) -> dict:
    body = await _body(request)
    body.pop("status", None)
    cols = store.load_config().get("collections") or []
    i = next((i for i, c in enumerate(cols) if c["id"] == cid), None)
    if i is None:
        raise HTTPException(404, "No such collection")
    cols[i] = {**cols[i], **body, "id": cid}  # fields left out stay as they were
    return _save(cols)[i]


@router.put("/{cid}", summary="Change a collection (fields left out stay as they were)")
async def put_collection(cid: str, request: Request):
    return await _update(cid, request)


@router.patch("/{cid}", summary="Change some fields of a collection")
async def patch_collection(cid: str, request: Request):
    return await _update(cid, request)


@router.delete("/{cid}", summary="Delete a collection; its Silo collection goes at the next sync")
def delete_collection(cid: str):
    cols = store.load_config().get("collections") or []
    if not any(c["id"] == cid for c in cols):
        raise HTTPException(404, "No such collection")
    _save([c for c in cols if c["id"] != cid])
    return {"ok": True}


@router.get("/{cid}/titles", summary="Titles a rules collection holds today, in order")
def titles(cid: str):
    return preview(PreviewReq(collection=get_collection(cid)))


@router.post("/{cid}/sync", summary="Sync collections to Silo now (all of them, so removals stay in step)")
def sync_one(cid: str, bg: BackgroundTasks, req: SyncReq | None = None):
    get_collection(cid)
    return _start_sync(bool(req and req.dry), bg)
