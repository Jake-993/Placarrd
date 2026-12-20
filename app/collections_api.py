"""HTTP endpoints for collections. The same router serves the web UI (/api) and
can be mounted on the public API too, so every action in the UI is in the API."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, BackgroundTasks, File, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel

from . import blocklist, collections, engine, posters, store

router = APIRouter(prefix="/collections", tags=["Collections"])
block_router = APIRouter(prefix="/blocklist", tags=["Blocklist"])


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


COLLECTION_FILTERS = ("Filters on rules collections and on lists Placarrd reads: `languages` (ISO 639-1 codes) with "
                      "`languages_mode` \"only\" or \"not\"; `genres` {\"include\": [...], \"exclude\": [...]}; "
                      "`years` {\"from\": 2000, \"to\": null}, the release year range, both ends inclusive, null for no limit "
                      "(swapped if given the wrong way round). Titles whose language, genres or year aren't known pass.")
COLLECTION_BODY = {"requestBody": {"required": True, "content": {"application/json": {
    "schema": {"type": "object", "additionalProperties": True},
    "example": {"name": "Modern favourites", "kind": "rules", "applies": "movie",
                "conditions": [{"field": "silo.rating_imdb", "op": "gte", "value": "7.5"}],
                "languages": ["en"], "languages_mode": "only",
                "genres": {"include": [], "exclude": ["Horror"]}, "years": {"from": 2000, "to": None}}}}}}


@router.post("", status_code=201, summary="Add a collection (languages defaults to [\"en\"], languages_mode to \"only\")",
             description=COLLECTION_FILTERS, openapi_extra=COLLECTION_BODY)
async def add_collection(request: Request):
    body = await _body(request)
    cols = store.load_config().get("collections") or []
    body["id"] = str(body.get("id") or uuid.uuid4().hex[:8])
    body.setdefault("languages", ["en"])  # new collections start on English only; [] means any language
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
    refresh: bool = False


def _item(r: dict) -> dict:
    return {"content_id": r["content_id"], "title": r["title"], "year": r["year"], "kind": r["kind"], "ids": r.get("ids") or {}}


@router.post("/preview", summary="Titles a collection would hold today, without saving it",
             description="For a list Placarrd reads (Trakt, Simkl, Seerr, IMDb, Letterboxd) this reads the list "
                         "(cached until its schedule says to read it again; refresh reads it now) and also returns "
                         "the list's titles that aren't on Silo. A Seerr collection with one per person lists each person.")
def preview(req: PreviewReq):
    col = collections.normalise(req.collection)
    rows = _main()._plan()
    if not collections.read_by_placarrd(col):
        got = collections.pick(col, rows)
        return {"count": len(got), "items": [_item(r) for r in got[:200]]}
    col["id"] = str(col.get("id") or "preview")
    try:
        read = collections.read_list(col, store.load_config().get("sources") or {}, force=req.refresh)
    except Exception as e:
        raise HTTPException(502, str(e))
    entries = read["entries"]
    out = {"listed": len(entries), "read": read["read"], "error": read["error"]}
    if collections.per_user(col):
        people, total, missing = [], [], []
        for g in collections.by_person(entries).values():
            members, miss = collections.pick_list(col, rows, g["entries"])
            people.append({"name": g["name"], "title": collections.person_title(col, g["name"]),
                           "count": len(members), "missing": len(miss)})
            total += members
            missing += miss
        got = total
        out["people"] = people
        return {**out, "count": len(got), "items": [_item(r) for r in got[:200]], "missing": len(missing),
                "missing_items": [collections._brief(e) for e in missing[:100]]}
    return {**out, **list_preview(col, rows, entries)}


def list_preview(col: dict, rows: list[dict], entries: list[dict]) -> dict:
    """Exactly what the collection will hold, in order, and what passes its filters but doesn't make it.
    items: titles on Silo, plus (when it holds the whole list) placeholders for the ones that aren't."""
    whole = collections.whole_list(col)
    got, missing = collections.pick_list(col, rows, entries)
    every = collections.pick_slots({**col, "limit": 0}, rows, entries)  # before the limit
    limit = col["limit"]
    if whole:
        kept = every[:limit] if limit else every
        if col["sort"]["field"]:  # sorted titles first; placeholders have nothing to sort by yet
            items = [_item(r) for r in got] + [{**collections._brief(e), "placeholder": True} for e, r in kept if r is None]
        else:
            items = [_item(r) if r is not None else {**collections._brief(e), "placeholder": True} for e, r in kept]
        over = [collections._brief(e) for e, _ in every[len(kept):]]
        not_on = []
    else:
        items = [_item(r) for r in got]
        shown = {r["content_id"] for r in got}
        over = [collections._brief(e) for e, r in every if r is not None and r["content_id"] not in shown]
        not_on = [collections._brief(e) for e, r in every if r is None]
    return {"whole": whole, "limit": limit, "count": sum(1 for i in items if not i.get("placeholder")),
            "placeholders": sum(1 for i in items if i.get("placeholder")), "items": items[:300],
            "over_limit": len(over), "over_limit_items": over[:100],
            "missing": len(missing), "missing_items": [collections._brief(e) for e in (missing if whole else not_on)[:100]]}


class SyncReq(BaseModel):
    dry: bool = False


def _start_sync(dry: bool, bg: BackgroundTasks) -> dict:
    if engine.RUN["running"]:
        raise HTTPException(409, "already running")
    _main()._mark_stale()
    bg.add_task(engine.run_collections, dry)
    return {"ok": True, "status": "/api/run"}


@router.post("/sync", summary="Sync every collection to Silo now (dry: report only)")
def sync_all(bg: BackgroundTasks, req: SyncReq | None = None):
    return _start_sync(bool(req and req.dry), bg)


@router.get("/arr/{app}", summary="Radarr's or Sonarr's quality profiles and root folders, for grabbing missing titles")
def arr_options(app: str):
    from . import missing
    if app not in ("radarr", "sonarr"):
        raise HTTPException(404, "radarr or sonarr")
    kind = "movie" if app == "radarr" else "series"
    conf = missing.arr(store.load_config(), kind)
    if not conf:
        raise HTTPException(409, f"{app.title()} isn't set up in Settings")
    try:
        return missing.Arr(conf, kind).options()
    except Exception as e:
        raise HTTPException(502, engine.short_error(e))


# ---------------------------------------------------------------- rows on Silo's pages
def _silo():
    cfg = store.load_config()
    if not cfg["silo"].get("url"):
        raise HTTPException(502, "Silo isn't set up yet")
    return engine.silo_client(cfg)


def _silo_call(fn, *a):
    try:
        return fn(*a)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, engine.short_error(e))


def _scope(scope: str, library_id: str | None) -> tuple[str, str | None]:
    if scope not in ("home", "library"):
        raise HTTPException(400, "scope is home or library")
    if scope == "library" and not library_id:
        raise HTTPException(400, "library_id is needed for a library page")
    return scope, (library_id if scope == "library" else None)


@router.get("/rows", summary="The rows on Silo's Home or a library page, in order, marking Placarrd's")
def rows(scope: str = "home", library_id: str | None = None):
    scope, lib = _scope(scope, library_id)
    silo = _silo()
    try:
        secs = silo.sections(scope, lib)
    except Exception as e:
        if getattr(e, "status", None) == 404:  # a Silo without customisable pages: nothing to arrange
            return {"scope": scope, "library_id": lib, "rows": [], "unsupported": True}
        raise HTTPException(502, engine.short_error(e))
    order = _silo_call(silo.section_order, scope, lib)
    ours = {}
    for key, st in collections.load_state().items():
        for sec_id in (st.get("rows") or {}).values():
            ours[str(sec_id)] = key
    names = {c["id"]: c["name"] for c in store.load_config().get("collections") or []}
    by_id = {str(x.get("id")): x for x in secs}
    ids = [i for i in order if i in by_id] + [i for i in by_id if i not in order]
    return {"scope": scope, "library_id": lib, "rows": [
        {"id": i, "title": by_id[i].get("title") or by_id[i].get("section_type"), "type": by_id[i].get("section_type"),
         "enabled": by_id[i].get("enabled", True), "featured": bool(by_id[i].get("featured")),
         "collection": ours.get(i), "collection_name": names.get(ours.get(i))} for i in ids]}


class OrderReq(BaseModel):
    scope: str = "home"
    library_id: str | None = None
    ordered_ids: list[str]


@router.put("/rows/order", summary="Reorder every row on Silo's Home or a library page")
def order_rows(req: OrderReq):
    scope, lib = _scope(req.scope, req.library_id)
    silo = _silo()
    have = set(_silo_call(silo.section_order, scope, lib))
    if set(req.ordered_ids) != have:
        raise HTTPException(409, "The rows on Silo changed. Reload and try again.")
    _silo_call(silo.set_section_order, scope, lib, req.ordered_ids)
    return rows(scope, lib)


class RowPatch(BaseModel):
    enabled: bool | None = None
    featured: bool | None = None


@router.patch("/rows/{row_id}", summary="Switch a row on or off, or make it the page's hero banner")
def patch_row(row_id: str, req: RowPatch):
    body = {k: v for k, v in req.model_dump().items() if v is not None}
    if not body:
        raise HTTPException(400, "Nothing to change")
    _silo_call(_silo().update_section, row_id, body)
    return {"ok": True}


@router.get("/on-silo", summary="Every collection on Silo, marked when Placarrd keeps it",
            description="For spotting a name that's already taken before the first sync. key is the Placarrd "
                        "collection it belongs to, or null for one Placarrd doesn't manage.")
def on_silo():
    try:
        everything = engine.silo_client(store.load_config()).admin_collections()
    except Exception as e:
        raise HTTPException(502, str(e))
    cols = store.load_config().get("collections") or []
    keyed = collections.ours(everything, [c["id"] for c in cols], collections.load_state())
    by_sid = {str(c.get("id")): k for k, cs in keyed.items() for c in cs}
    return [{"id": str(c.get("id")), "title": c.get("title") or "", "items": c.get("item_count"),
             "key": by_sid.get(str(c.get("id")))} for c in everything]


@router.get("/art", summary="Poster for a title that isn't on Silo yet",
            description="The real poster for a list title you don't have, from TMDB (when a TMDB key is set) or "
                        "Radarr/Sonarr's lookup, cached in /data/art. 204 (no content) when neither has one.",
            response_class=Response, responses={200: {"content": {"image/jpeg": {}}}, 204: {"description": "No poster found"}})
def missing_art(kind: str = "movie", tmdb: str = "", tvdb: str = "", imdb: str = "", title: str = "", year: int | None = None):
    from . import art
    ids = {k: v for k, v in (("tmdb_id", tmdb), ("tvdb_id", tvdb), ("imdb_id", imdb)) if v}
    got = art.poster(store.load_config(), "movie" if kind == "movie" else "series", ids, title, year)
    if not got:  # not an error: the preview shows a plain card instead
        return Response(status_code=204, headers={"Cache-Control": "max-age=3600"})
    return Response(got, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})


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


@router.put("/{cid}", summary="Change a collection (fields left out stay as they were)",
            description=COLLECTION_FILTERS, openapi_extra=COLLECTION_BODY)
async def put_collection(cid: str, request: Request):
    return await _update(cid, request)


@router.patch("/{cid}", summary="Change some fields of a collection",
              description=COLLECTION_FILTERS + " For example {\"years\": {\"from\": 2025, \"to\": null}}.",
              openapi_extra={"requestBody": {"required": True, "content": {"application/json": {
                  "schema": {"type": "object", "additionalProperties": True}, "example": {"years": {"from": 2025, "to": None}}}}}})
async def patch_collection(cid: str, request: Request):
    return await _update(cid, request)


@router.delete("/{cid}", summary="Delete a collection; its Silo collection goes at the next sync")
def delete_collection(cid: str):
    cols = store.load_config().get("collections") or []
    if not any(c["id"] == cid for c in cols):
        raise HTTPException(404, "No such collection")
    _save([c for c in cols if c["id"] != cid])
    posters.remove_custom(cid)
    blocklist.drop_collection(cid)
    return {"ok": True}


@router.get("/{cid}/poster", summary="The poster this collection gets on Silo (JPEG)",
            response_class=Response, responses={200: {"content": {"image/jpeg": {}}}},
            description="kind=auto shows the generated Placarrd poster (name= previews another name), kind=custom "
                        "the uploaded one (404 if none). Without kind: what its poster setting would send.")
def get_poster(cid: str, kind: str | None = None, name: str | None = None):
    col = next((c for c in store.load_config().get("collections") or [] if c["id"] == cid), {"id": cid, "name": name or "Collection"})
    if kind == "custom" or (kind is None and col.get("poster") == "custom"):
        data = posters.custom(cid)
        if data is None:
            if kind == "custom":
                raise HTTPException(404, "No poster uploaded for this collection")
        else:
            return Response(data, media_type="image/jpeg", headers={"Cache-Control": "no-store"})
    return Response(posters.generate(name or col.get("name") or "Collection"), media_type="image/jpeg",
                    headers={"Cache-Control": "max-age=3600"})


@router.get("/{cid}/poster/info", summary="Whether this collection has an uploaded poster")
def poster_info(cid: str):
    return {"uploaded": posters.custom_path(cid).exists(), "modes": list(posters.MODES)}


@router.put("/{cid}/poster", summary="Upload a poster for this collection (JPEG, PNG or WebP, up to 10 MB)",
            description="Cropped to 2:3 at 1000x1500. Set the collection's poster to \"custom\" to use it; "
                        "it goes to Silo at the next sync.")
async def upload_poster(cid: str, image: UploadFile = File(...)):
    try:
        sig = posters.save_custom(cid, await image.read(posters.MAX_UPLOAD + 1))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "hash": sig}


@router.delete("/{cid}/poster", summary="Remove this collection's uploaded poster")
def delete_poster(cid: str):
    posters.remove_custom(cid)
    return {"ok": True}


@router.get("/{cid}/titles", summary="Titles a collection holds today, in order (and, for lists, what isn't on Silo)")
def titles(cid: str):
    return preview(PreviewReq(collection=get_collection(cid)))


@router.post("/{cid}/sync", summary="Sync collections to Silo now (all of them, so removals stay in step)")
def sync_one(cid: str, bg: BackgroundTasks, req: SyncReq | None = None):
    get_collection(cid)
    return _start_sync(bool(req and req.dry), bg)


# ---------------------------------------------------------------- blocklist
class BlockReq(BaseModel):
    item: dict
    scope: str = "all"


class BlockScope(BaseModel):
    scope: str


def _scope_ok(scope: str) -> str:
    scope = str(scope or "all")
    if scope != "all" and not any(c["id"] == scope for c in store.load_config().get("collections") or []):
        raise HTTPException(404, "No such collection")
    return scope


@block_router.get("", summary="Titles kept out of collections",
                  description="scope is \"all\" (every collection) or a collection id.")
def list_blocked():
    return blocklist.load()


@block_router.post("", status_code=201, summary="Keep a title out of one collection or every collection",
                   description="item: a title as the previews give it (content_id, tmdb_id, tvdb_id, imdb_id, title, year, kind; "
                               "any one id will do). scope: \"all\" or a collection id. Applies from the next sync.")
def block(req: BlockReq):
    try:
        got = blocklist.add(req.item, _scope_ok(req.scope))
    except ValueError as e:
        raise HTTPException(400, str(e))
    _main()._mark_stale()
    return got


@block_router.patch("/{bid}", summary="Change whether a blocked title is kept out of one collection or every one")
def rescope(bid: str, req: BlockScope):
    got = blocklist.update(bid, _scope_ok(req.scope))
    if not got:
        raise HTTPException(404, "Not on the blocklist")
    _main()._mark_stale()
    return got


@block_router.delete("/{bid}", summary="Let a title back in")
def unblock(bid: str):
    if not blocklist.remove(bid):
        raise HTTPException(404, "Not on the blocklist")
    _main()._mark_stale()
    return {"ok": True}

