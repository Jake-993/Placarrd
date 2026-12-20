from __future__ import annotations

import hashlib
import json
import io
import logging
from collections import OrderedDict
from contextlib import asynccontextmanager
import threading
import time
from pathlib import Path

import re

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from pydantic import BaseModel
from typing import Literal, Optional

from . import collections, collections_api, engine, languages, lists, live, placeholders, store, updates, version, webhooks
from .designs import default_overlays
from .render import render_to_jpeg
from .sources import FIELDS, SAMPLES, SOURCES, TYPES, test_source
from .templating import OPS, normalise_active

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
ROOT = Path(__file__).resolve().parent
_cache: dict = {}


@asynccontextmanager
async def lifespan(app):
    threading.Thread(target=engine.scheduler, daemon=True).start()
    webhooks.ensure_token()
    from .api import ensure_key
    ensure_key()
    threading.Thread(target=webhooks.worker, daemon=True).start()
    threading.Thread(target=live.worker, daemon=True).start()
    threading.Thread(target=warm_library, daemon=True).start()
    yield


app = FastAPI(title="Placarrd", version=version.VERSION, docs_url=None, redoc_url=None, lifespan=lifespan)


@app.middleware("http")
async def basic_auth(request: Request, call_next):
    """Optional login: set PLACARRD_USERNAME and PLACARRD_PASSWORD to require one."""
    import base64
    import hmac
    import os
    user, pw = os.environ.get("PLACARRD_USERNAME", ""), os.environ.get("PLACARRD_PASSWORD", "")
    # webhooks carry their own token, and the public API its own key, instead
    if pw and not request.url.path.startswith(("/api/webhook/", "/api/v1/")):
        got = request.headers.get("authorization", "")
        ok = False
        if got.lower().startswith("basic "):
            try:
                u, _, p = base64.b64decode(got[6:]).decode().partition(":")
                ok = hmac.compare_digest(u, user or u) and hmac.compare_digest(p, pw)
            except Exception:
                ok = False
        if not ok:
            return Response("Login required", status_code=401, headers={"WWW-Authenticate": 'Basic realm="Placarrd"'})
    return await call_next(request)


@app.middleware("http")
async def fresh_ui(request: Request, call_next):
    """Browsers otherwise keep an old app.js after an update and miss fixes.
    no-cache still lets them reuse it when the ETag hasn't changed."""
    resp = await call_next(request)
    path = request.url.path
    if path == "/" or path.endswith((".js", ".css", ".html")):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


# ---------------------------------------------------------------- config
@app.get("/api/config")
def get_config():
    return store.public_config()


def _validate(cfg) -> dict:
    """Reject anything that would lose overlays; fill gaps in the rest."""
    if not isinstance(cfg, dict):
        raise HTTPException(400, "Config must be an object")
    ovs = cfg.get("overlays")
    if not isinstance(ovs, list) or not ovs:
        raise HTTPException(400, "Config needs at least one overlay")
    seen = set()
    for i, ov in enumerate(ovs):
        if not isinstance(ov, dict) or not isinstance(ov.get("layers"), list) or not ov.get("id"):
            raise HTTPException(400, f"Overlay {i + 1} is incomplete")
        if ov["id"] in seen:
            raise HTTPException(400, f"Overlay {i + 1} has a duplicate id")
        seen.add(ov["id"])
        ov.setdefault("name", "Overlay")
        ov.setdefault("enabled", True)
        ov.setdefault("slot", "Main")
        ov["show_with"] = [x for x in ov.get("show_with") or [] if isinstance(x, str) and x != ov["id"]]
        ov["applies"] = ov.get("applies") if ov.get("applies") in ("movie", "series", "both") else "both"
        ov["match"] = "any" if ov.get("match") == "any" else "all"
        ov["conditions"] = [c for c in ov.get("conditions") or [] if isinstance(c, dict)]
        ov["layers"] = [l for l in ov["layers"] if isinstance(l, dict)]
        if not isinstance(ov.get("sample"), dict):
            ov["sample"] = {}
        try:
            active = normalise_active(ov.get("active"))
        except ValueError as e:
            raise HTTPException(400, f"Overlay {i + 1} ({ov['name']}): {e}")
        if active:
            ov["active"] = active
        else:
            ov.pop("active", None)
    for ov in ovs:  # pairs with deleted overlays go
        ov["show_with"] = [x for x in dict.fromkeys(ov["show_with"]) if x in seen]
    cols = cfg.get("collections", [])
    if not isinstance(cols, list):
        raise HTTPException(400, "“collections” must be a list")
    ids = set()
    for i, c in enumerate(cols):
        if not isinstance(c, dict) or not c.get("id") or not isinstance(c.get("id"), str):
            raise HTTPException(400, f"Collection {i + 1} is incomplete")
        if c["id"] in ids:
            raise HTTPException(400, f"Collection {i + 1} has a duplicate id")
        ids.add(c["id"])
    cfg["collections"] = [collections.normalise(c) for c in cols]
    for key in ("silo", "sources", "schedule", "webhooks", "updates"):
        if key in cfg and not isinstance(cfg[key], dict):
            raise HTTPException(400, f"“{key}” must be an object")
    return cfg


@app.put("/api/config")
async def put_config(request: Request):
    try:
        cfg = await request.json()
    except Exception:
        raise HTTPException(400, "Not valid JSON")
    before = store.load_config()
    store.save_config(_validate(cfg))
    _config_saved(before, store.load_config())
    return store.public_config()


@app.get("/api/meta")
def meta():
    names = {"silo": "Silo", "api": "API labels", **{s["key"]: s["name"] for s in SOURCES}}
    return {
        "fields": [{"key": k, "label": lab, "type": t, "kind": kind, "source": src, "source_name": names[src]}
                   for src, group in FIELDS.items() for (k, lab, t, kind, _) in group],
        "types": TYPES, "samples": SAMPLES, "ops": OPS, "sources": SOURCES,
        "lists": {"providers": lists.PROVIDERS, "seerr_status": lists.SEERR_STATUS},
        "languages": languages.NAMES,
        "formatters": [
            ["when", "today · tomorrow · in 5 days · 3 days ago"], ["recent", "today · yesterday · this week · this month"], ["date", "WED 23 DEC"], ["date_long", "23 DECEMBER"],
            ["month", "MARCH 2027"], ["weekday", "WED"], ["plural:person:people", "person or people, by the number"],
            ["ordinal", "1st, 2nd, 3rd"], ["default:text", "use text when empty"], ["join: / ", "join a list"],
        ],
    }


@app.get("/api/version")
def get_version():
    """The running version, the commit it was built from, and its channel (release, main or dev)."""
    return version.info()


@app.get("/api/updates")
def get_updates(force: bool = False):
    """Ask GitHub whether there's a newer Placarrd. Cached for 6 hours; force=true checks now."""
    return updates.check(force)


@app.get("/api/presets")
def presets():
    return default_overlays()


@app.get("/api/check")
def check():
    cfg = store.load_config()
    out = {}
    try:
        if not cfg["silo"]["url"]:
            raise RuntimeError("Not set up")
        engine.silo_client(cfg).ping()
        out["silo"] = {"ok": True}
    except Exception as e:
        out["silo"] = {"ok": False, "error": str(e)}
    for k, c in cfg["sources"].items():
        if c.get("enabled"):
            err = engine.RUN.get("sources", {}).get(k)
            out[k] = {"ok": not err, "error": err or ""}
    return out


@app.post("/api/test/{source}")
def test(source: str):
    if source != "silo" and source not in {s["key"] for s in SOURCES}:
        raise HTTPException(404, "Unknown source")
    cfg = store.load_config()
    if source == "silo":
        try:
            n = len(engine.silo_client(cfg).list_items("series", cfg["silo"].get("library_id") or None))
            return {"ok": True, "detail": f"Connected · {n} series"}
        except Exception as e:
            return {"ok": False, "detail": "Not set up" if not cfg["silo"].get("url") else engine.short_error(e)}
    if source == "placeholders":
        return placeholders.test(cfg)
    return test_source(source, cfg["sources"].get(source, {}), cfg["timezone"])


# ---------------------------------------------------------------- library
# The slow part of the library is reading Silo's catalog and every source; working out which
# overlays each title gets from that data is quick. So the two are cached apart: saving an
# overlay only re-picks overlays, and once the data is old the page is served from it while a
# fresh copy is fetched behind it, rather than making the page wait for the whole fetch.
PLAN_TTL = 600
_plan_lock = threading.Lock()  # many thumbnail requests arrive at once: only one of them fetches
_rows_lock = threading.Lock()


def _inputs_key(cfg: dict) -> str:
    """The settings that decide what data is fetched (not the overlays)."""
    return json.dumps([cfg.get("silo"), cfg.get("sources"), cfg.get("timezone")], sort_keys=True, default=str)


def _config_saved(before: dict, after: dict) -> None:
    live.poke()
    if _inputs_key(before) != _inputs_key(after):
        _cache.clear()  # a different Silo or source: what we have is for the old one
    else:
        _cache.pop("rows", None)  # same data, overlays may have changed: re-pick them


def _mark_stale() -> None:
    """Silo is about to change (a run, placeholders removed): fetch afresh on the next look,
    but keep showing what we have meanwhile."""
    inp = _cache.get("inputs")
    if inp:
        _cache["inputs"] = (0, *inp[1:])


def _fetch_inputs(cfg: dict) -> None:
    if not cfg["silo"].get("url"):
        raise HTTPException(502, "Silo isn't set up yet")
    try:
        items, indexes, errors = engine.fetch_inputs(cfg)
    except Exception as e:
        raise HTTPException(502, f"Couldn't read Silo: {engine.short_error(e)}")
    engine.RUN["sources"] = errors
    _cache["inputs"] = (time.time(), items, indexes, errors)


def _refresh_behind() -> None:
    if not _plan_lock.acquire(blocking=False):
        return  # already fetching
    try:
        _fetch_inputs(store.load_config())
    except Exception as e:
        logging.getLogger("placarrd").warning("library refresh: %s", getattr(e, "detail", e))
    finally:
        _plan_lock.release()


def _rows() -> tuple[list, dict, dict]:
    """(rows, rows by content id, source errors) from the cached data."""
    inp = _cache["inputs"]
    got = _cache.get("rows")
    day = engine.Clock(store.load_config()["timezone"]).today  # overlays with active dates switch on and off at midnight: re-pick on a new day
    if not got or got[0] is not inp or got[3] != day:
        with _rows_lock:
            inp, got = _cache["inputs"], _cache.get("rows")
            if not got or got[0] is not inp or got[3] != day:
                rows = engine.build_rows(store.load_config(), inp[1], inp[2])
                got = _cache["rows"] = (inp, rows, {r["content_id"]: r for r in rows}, day)
    engine.relabel(got[1], store.load_config())  # labels set through the API since
    return got[1], got[2], got[0][3]


def cached_row(content_id: str) -> dict | None:
    """A title from what's already loaded, without fetching anything."""
    return _rows()[1].get(content_id) if "inputs" in _cache else None


def plan_errors() -> dict:
    """Sources that failed on the last fetch."""
    return _cache["inputs"][3] if "inputs" in _cache else {}


def _plan(refresh: bool = False) -> list:
    asked = time.time()
    inp = _cache.get("inputs")
    if refresh or not inp:
        with _plan_lock:
            inp = _cache.get("inputs")
            if not inp or (refresh and inp[0] < asked):  # another request may have just fetched it
                _fetch_inputs(store.load_config())
    elif asked - inp[0] > PLAN_TTL and not _plan_lock.locked():
        threading.Thread(target=_refresh_behind, daemon=True).start()
    return _rows()[0]


def warm_library() -> None:
    """At startup, so the first visit doesn't wait for the whole fetch."""
    try:
        if store.load_config()["silo"].get("url"):
            _refresh_behind()
    except Exception as e:
        logging.getLogger("placarrd").warning("library warm-up: %s", e)


@app.get("/api/library")
def library(request: Request, refresh: bool = False):
    try:
        rows = _plan(refresh)
        _, _, errors = _rows()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, str(e))
    state = store.load_state()
    body = json.dumps({"rows": [{**{k: v for k, v in r.items() if k != "poster_url" and not k.startswith("_")},
                                 "applied": state.get(r["content_id"], {}).get("overlays", [])} for r in rows],
                       "errors": errors}, separators=(",", ":"), default=str).encode()
    headers = {"Vary": "Accept-Encoding"}
    if len(body) > 1024 and "gzip" in request.headers.get("accept-encoding", ""):
        import gzip
        body = gzip.compress(body, 5)  # thousands of titles' data shrinks about tenfold
        headers["Content-Encoding"] = "gzip"
    return Response(body, media_type="application/json", headers=headers)


SOURCE_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")


def _clean_poster(source: str) -> bytes:
    if source in ("sample:series", "sample:movie"):
        return (ROOT / "static" / "samples" / f"sample-{source.split(':', 1)[1]}.jpg").read_bytes()
    if source.startswith("sample:") or not SOURCE_RE.match(source):
        raise HTTPException(404, "No such poster")
    orig = store.original_path(source)
    if orig.exists():
        return orig.read_bytes()
    _plan()
    row = _rows()[1].get(source)
    if not row or not row.get("poster_url"):
        raise HTTPException(404, "No poster for this title")
    try:
        silo = engine.silo_client(store.load_config())
        try:
            return silo.original_poster(source)  # what a run would back up and overlay
        except Exception:
            return silo.download_poster(source, row["poster_url"])  # the card-size copy still previews
    except Exception as e:
        raise HTTPException(502, f"Couldn't fetch the poster: {e}")


_thumbs: "OrderedDict[tuple, bytes]" = OrderedDict()


def _thumb(data: bytes, w: int) -> bytes:
    """Small posters for lists, cached by content hash (only the small copies are kept)."""
    from PIL import Image
    key = (hashlib.md5(data).hexdigest(), w)
    if key in _thumbs:
        _thumbs.move_to_end(key)
        return _thumbs[key]
    im = Image.open(io.BytesIO(data)).convert("RGB")
    im.thumbnail((w, w * 2))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=82)
    _thumbs[key] = out.getvalue()
    if len(_thumbs) > 3000:
        _thumbs.popitem(last=False)
    return _thumbs[key]


@app.get("/api/poster/{source}")
def poster(source: str, w: int = 0):
    data = _clean_poster(source)
    if 16 <= w <= 600:
        data = _thumb(data, w)
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "max-age=600"})


class RenderReq(BaseModel):
    source: str
    layers: list
    vars: dict = {}


@app.post("/api/render")
def render(req: RenderReq):
    layers = [l for l in req.layers if isinstance(l, dict)]
    return Response(render_to_jpeg(_clean_poster(req.source), layers, req.vars, quality=88),
                    media_type="image/jpeg")


@app.get("/api/preview/{content_id}")
def preview(content_id: str):
    f = store.preview_path(content_id)
    if not f.exists():
        raise HTTPException(404)
    return FileResponse(f, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------- image assets
ASSET_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,80}\.png$")


@app.get("/api/assets")
def list_assets():
    own = sorted(f.name for f in store.assets_dir().glob("*.png"))
    return own + [n for n in store.builtin_assets() if n not in own]


@app.post("/api/assets")
async def upload_asset(request: Request):
    from PIL import Image
    form = await request.form()
    up = form.get("file")
    if up is None or not hasattr(up, "read"):
        raise HTTPException(400, "No file")
    data = await up.read()
    if len(data) > 8 * 1024 * 1024:
        raise HTTPException(413, "Images must be under 8 MB")
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception:
        raise HTTPException(400, "That isn't an image Placarrd can read")
    stem = re.sub(r"[^A-Za-z0-9 _.-]", "", Path(getattr(up, "filename", "") or "image").stem).strip(" .")[:60] or "image"
    name, n = f"{stem}.png", 2
    while (store.assets_dir() / name).exists():
        name, n = f"{stem}-{n}.png", n + 1
    im.convert("RGBA").save(store.assets_dir() / name, "PNG")  # always stored as PNG, metadata stripped
    return {"name": name, "width": im.width, "height": im.height}


@app.get("/api/assets/{name}")
def get_asset(name: str):
    f = store.asset_path(name) if ASSET_RE.match(name) else None
    if f is None:
        raise HTTPException(404)
    return FileResponse(f, media_type="image/png")


@app.delete("/api/assets/{name}")
def delete_asset(name: str):
    f = store.assets_dir() / name
    if not ASSET_RE.match(name) or not f.exists():
        if ASSET_RE.match(name) and name in store.builtin_assets():
            raise HTTPException(409, "This image comes with Placarrd, so it can't be deleted")
        raise HTTPException(404)
    f.unlink()
    return {"ok": True}


# ---------------------------------------------------------------- sharing designs
@app.get("/api/export")
def export(ids: str = ""):
    """Overlays plus the images they use, as one file someone else can import."""
    import base64
    cfg = store.load_config()
    want = {i for i in ids.split(",") if i}
    ovs = [o for o in cfg["overlays"] if not want or o["id"] in want]
    assets = {}
    for o in ovs:
        for l in o["layers"]:
            name = l.get("asset")
            f = store.asset_path(str(name or "")) if name and ASSET_RE.match(str(name)) else None
            if l.get("type") == "image" and f is not None:
                assets[name] = base64.b64encode(f.read_bytes()).decode()
    body = {"placarrd": 1, "overlays": ovs, "assets": assets}
    fname = "placarrd-overlays.json" if len(ovs) != 1 else re.sub(r"[^A-Za-z0-9-]+", "-", ovs[0]["name"]).strip("-").lower() + ".placarrd.json"
    return Response(json.dumps(body, indent=2), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@app.post("/api/import")
async def import_overlays(request: Request):
    """Accepts an export file; saves its images and returns its overlays with fresh ids."""
    import base64
    import uuid
    from PIL import Image
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(400, "That file isn't a Placarrd export")
    if not isinstance(body, dict) or not isinstance(body.get("overlays"), list):
        raise HTTPException(400, "That file isn't a Placarrd export")
    renamed = {}
    for name, b64 in (body.get("assets") or {}).items():
        try:
            im = Image.open(io.BytesIO(base64.b64decode(b64)))
            im.load()
        except Exception:
            continue
        stem = re.sub(r"[^A-Za-z0-9 _.-]", "", Path(str(name)).stem).strip(" .")[:60] or "image"
        new, n = f"{stem}.png", 2
        while (store.assets_dir() / new).exists():
            new, n = f"{stem}-{n}.png", n + 1
        im.convert("RGBA").save(store.assets_dir() / new, "PNG")
        renamed[name] = new
    out = []
    for o in body["overlays"]:
        if not isinstance(o, dict) or not isinstance(o.get("layers"), list):
            continue
        o = {**o, "id": uuid.uuid4().hex[:8]}
        o["layers"] = [{**l, "id": uuid.uuid4().hex[:8], **({"asset": renamed.get(l.get("asset"), l.get("asset"))} if l.get("type") == "image" else {})}
                       for l in o["layers"] if isinstance(l, dict)]
        out.append(_validate({"overlays": [o]})["overlays"][0])
    if not out:
        raise HTTPException(400, "No overlays in that file")
    return {"overlays": out, "assets": list(renamed.values())}


# ---------------------------------------------------------------- runs
class RunReq(BaseModel):
    dry: bool = False
    force: bool = False
    kind: Optional[Literal["movie", "series"]] = None  # only Movies or only Shows
    overlay: Optional[str] = None  # only the titles one overlay touches (its id)


@app.post("/api/run")
def start_run(req: RunReq, bg: BackgroundTasks):
    if engine.RUN["running"]:
        raise HTTPException(409, "already running")
    if req.kind and not store.load_config()["silo"].get("movies" if req.kind == "movie" else "series", True):
        raise HTTPException(400, f"{engine.KIND_NAMES[req.kind]} are switched off in Settings")
    if req.overlay and not any(o["id"] == req.overlay for o in store.load_config()["overlays"]):
        raise HTTPException(404, "No overlay with that id")
    _mark_stale()
    if not req.dry:
        cfg = store.load_config()
        if not cfg["schedule"].get("armed"):
            cfg["schedule"]["armed"] = True  # first real apply: the schedule may take over from here
            store.save_config(cfg)
    bg.add_task(engine.run, req.dry, req.force, 120, req.kind, req.overlay)
    return {"ok": True}


@app.post("/api/run/cancel")
def cancel_run():
    if not engine.cancel():
        raise HTTPException(409, "Nothing to cancel" if not engine.RUN["running"] else "A collections sync can't be stopped part-way")
    _mark_stale()
    return {"ok": True}


@app.post("/api/restore")
def restore(bg: BackgroundTasks):
    if engine.RUN["running"]:
        raise HTTPException(409, "already running")
    bg.add_task(engine.restore_all)
    return {"ok": True}


@app.get("/api/placeholders")
def list_placeholders():
    return sorted(({"key": k, "title": v.get("title"), "year": v.get("year"), "kind": v.get("kind"),
                    "release": v.get("release"), "release_type": v.get("release_type"), "reason": v.get("reason")}
                   for k, v in placeholders.load_state().items()), key=lambda r: r.get("release") or "9999")


@app.get("/api/placeholders/live")
def placeholders_live():
    return live.status()


@app.post("/api/placeholders/remove")
def remove_placeholders():
    if engine.RUN["running"]:
        raise HTTPException(409, "a run is going; try again when it finishes")
    n = placeholders.remove_all(store.load_config())
    _mark_stale()
    return {"ok": True, "removed": n}


# ---------------------------------------------------------------- Sonarr / Radarr webhooks
@app.post("/api/webhook/{arr}")
async def webhook(arr: str, request: Request, token: str = ""):
    if arr not in ("sonarr", "radarr"):
        raise HTTPException(404, "Use /api/webhook/sonarr or /api/webhook/radarr")
    if not webhooks.token_ok(token):
        raise HTTPException(401, "Wrong or missing token. Copy the address from Placarrd → Settings → Webhooks")
    if not (store.load_config().get("webhooks") or {}).get("enabled", True):
        raise HTTPException(409, "Webhooks are switched off in Placarrd → Settings")
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(400, "Not valid JSON")
    if not isinstance(body, dict):
        raise HTTPException(400, "Not a Sonarr or Radarr event")
    return webhooks.receive(arr, body)


@app.get("/api/webhooks")
def webhook_status():
    return {"token": webhooks.ensure_token(), "pending": webhooks.pending(), "events": list(webhooks.EVENTS)}


@app.post("/api/webhooks/token")
def webhook_new_token():
    return {"token": webhooks.new_token()}


# ---------------------------------------------------------------- collections
app.include_router(collections_api.router, prefix="/api")
app.include_router(collections_api.block_router, prefix="/api")


@app.get("/api/silo/libraries")
def silo_libraries():
    cfg = store.load_config()
    if not cfg["silo"].get("url"):
        raise HTTPException(502, "Silo isn't set up yet")
    hit = _cache.get("libraries")
    if hit and time.time() - hit[0] < 300:
        return hit[1]
    try:
        libs = engine.silo_client(cfg).libraries()
    except Exception as e:
        raise HTTPException(502, f"Couldn't read Silo's libraries: {engine.short_error(e)}")
    _cache["libraries"] = (time.time(), libs)
    return libs


@app.get("/api/run")
def run_status():
    return engine.RUN


# ---------------------------------------------------------------- public API (/api/v1, see app/api.py)
@app.get("/api/apikey")
def api_key():
    from .api import ensure_key, env_key
    return {"key": ensure_key(), "from_env": bool(env_key())}


@app.post("/api/apikey")
def api_new_key():
    from .api import new_key
    return {"key": new_key(), "from_env": False}


@app.get("/api/docs", include_in_schema=False)
def api_docs():
    return FileResponse(ROOT / "static" / "api-docs.html", headers={"Cache-Control": "no-cache"})


from .api import api as public_api  # noqa: E402  (imports this module's routes)
app.mount("/api/v1", public_api)
app.mount("/fonts", StaticFiles(directory=ROOT.parent / "fonts"), name="fonts")


class AppFiles(StaticFiles):
    """The web app's files, plus index.html for the app's page addresses (/designer/new-season,
    /settings/sonarr, /setup/silo...) so a refresh or a shared link opens that page.
    Anything else that isn't there, API routes included, stays a 404."""

    PAGES = {"designer", "collections", "library", "activity", "settings", "setup"}

    async def get_response(self, path, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as e:
            if e.status_code != 404 or path.split("/")[0] not in self.PAGES:
                raise
            return FileResponse(ROOT / "static" / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/", AppFiles(directory=ROOT / "static", html=True), name="static")
