"""Placarrd's public REST API, served at /api/v1.

For other programs: Home Assistant, n8n, Homepage and Uptime Kuma, scripts and other *arr tools.
Everything the web app can do is here, behind an API key (Settings → API, or PLACARRD_API_KEY).
The key goes in an X-Api-Key header, an "Authorization: Bearer" header or an ?apikey= parameter.

Docs: /api/docs (interactive) and /api/v1/openapi.json. /api/v1/health needs no key.

The web app keeps its own /api/... routes; those aren't a stable interface. This one is:
within v1, fields and endpoints are only ever added, never renamed or removed.

Adding a feature: add its endpoints here (or in an APIRouter included at the bottom), with
response models so the docs show what comes back, and a line in CHANGELOG.md.
"""
from __future__ import annotations

import base64
import hmac
import json
import os
import re
import secrets
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Literal, Optional, Union

from fastapi import APIRouter, BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request, Security
from fastapi.responses import Response
from fastapi.security import APIKeyHeader, APIKeyQuery, HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import __version__, engine, labels, live, placeholders, store, updates, version, webhooks
from .designs import default_overlays, seasonal_overlays
from .render import TV_CARD_PX, TV_MIN_FONT, readability, render_to_jpeg
from .sources import SAMPLES, SOURCES, Clock
from .templating import in_season, paired

API_VERSION = "1"


class _UI:
    """The web app's handlers (app/main.py), looked up when used: main mounts this module, so
    importing it here at load time would be circular."""

    def __getattr__(self, name):
        from . import main
        return getattr(main, name)


ui = _UI()


# ------------------------------------------------------------------ the key
def env_key() -> str:
    return os.environ.get("PLACARRD_API_KEY", "").strip()


def ensure_key() -> str:
    """The API key: PLACARRD_API_KEY if set, else a random one made once and kept in config.json."""
    if env_key():
        return env_key()
    with store._lock:
        key = (store.load_config().get("api") or {}).get("key")
        if key:
            return key
        return _write_key(secrets.token_hex(16))


def _write_key(key: str) -> str:
    with store._lock:
        saved = store._read("config.json", {})
        saved = saved if isinstance(saved, dict) else {}
        saved["api"] = {**(saved.get("api") if isinstance(saved.get("api"), dict) else {}), "key": key}
        store._write("config.json", saved)
        return key


def new_key() -> str:
    if env_key():
        raise HTTPException(409, "The API key is set by PLACARRD_API_KEY. Change it there instead.")
    return _write_key(secrets.token_hex(16))


_header = APIKeyHeader(name="X-Api-Key", auto_error=False, description="The API key from Settings → API.")
_query = APIKeyQuery(name="apikey", auto_error=False, description="The API key, for tools that can only set a URL.")
_bearer = HTTPBearer(auto_error=False, description="The API key as a bearer token.")


def require_key(h: Optional[str] = Security(_header), q: Optional[str] = Security(_query),
                b: Optional[HTTPAuthorizationCredentials] = Security(_bearer)) -> None:
    given = h or (b.credentials if b else None) or q
    if not given or not hmac.compare_digest(str(given), ensure_key()):
        raise HTTPException(401, "Missing or wrong API key. Find it in Placarrd → Settings → API.",
                            headers={"WWW-Authenticate": "Bearer"})


# ------------------------------------------------------------------ app and routers
class Error(BaseModel):
    detail: str = Field(examples=["Missing or wrong API key. Find it in Placarrd → Settings → API."])


ERRORS = {401: {"model": Error, "description": "Missing or wrong API key"}}
TAGS = [
    {"name": "System", "description": "Health, status and connections to Silo and the other services."},
    {"name": "Overlays", "description": "The overlay designs: their rules (when they show) and layers (what they draw). "
                                        "Order matters: an overlay higher in the list draws on top, and only the first match in each slot is used, unless overlays are set to show together (show_with)."},
    {"name": "Library", "description": "Titles on Silo, the data Placarrd has for each and the overlays they get. "
                                       "Refresh one title without a full run."},
    {"name": "Labels", "description": "Tags that other programs put on a title, such as “requested” with the text “Requested by Sam”, "
                                      "or “leaving” that expires on Friday. Overlays use them through the api.labels, api.text and "
                                      "api.expires_in fields. Target a title by its Silo id, or by TMDB, TVDB or IMDb id."},
    {"name": "Runs", "description": "Start a run (apply overlays to every title), a dry run (previews only) or a restore of every original poster."},
    {"name": "Settings", "description": "Silo, schedule and service settings. API keys come back masked as ••••••••; send that back unchanged to keep a key."},
    {"name": "Placeholders", "description": "Coming-soon placeholders on Silo."},
    {"name": "Webhooks", "description": "The Sonarr and Radarr webhook addresses and recent events."},
    {"name": "Images", "description": "Images that image layers can use."},
    {"name": "Collections", "description": "Server collections on Silo, kept up to date from rules or from TMDB and MDBList lists. "
                                           "Placarrd only changes collections it created."},
    {"name": "Backup", "description": "Export and import overlays, or the whole setup, as JSON."},
]

api = FastAPI(
    title="Placarrd API", version=f"{API_VERSION} (Placarrd {__version__})",
    description=(
        "Placarrd draws overlays on Silo posters. This API covers everything the web app does.\n\n"
        "**Authentication:** send the API key from *Settings → API* as an `X-Api-Key` header, "
        "an `Authorization: Bearer <key>` header, or an `?apikey=` parameter. `/health` needs no key.\n\n"
        "**Errors** come back as `{\"detail\": \"…\"}` with a 4xx or 5xx status.\n\n"
        "**Stability:** within v1, fields and endpoints are only added, never renamed or removed."),
    openapi_tags=TAGS, docs_url=None, redoc_url=None, openapi_url="/openapi.json",
)
if os.environ.get("PLACARRD_API_CORS"):
    from fastapi.middleware.cors import CORSMiddleware
    api.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in os.environ["PLACARRD_API_CORS"].split(",")],
                       allow_methods=["*"], allow_headers=["*"])


def router(tag: str, prefix: str = "") -> APIRouter:
    return APIRouter(prefix=prefix, tags=[tag], dependencies=[Depends(require_key)], responses=ERRORS)


def _iso(ts) -> Optional[str]:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat() if ts else None


JPEG = {200: {"content": {"image/jpeg": {}}, "description": "A JPEG image"}}
PNG = {200: {"content": {"image/png": {}}, "description": "A PNG image"}}


# ------------------------------------------------------------------ System
class Health(BaseModel):
    status: Literal["ok"] = "ok"
    version: str = Field(description="Placarrd version", examples=[__version__])
    api: str = Field(description="API version", examples=[API_VERSION])


class RunInfo(BaseModel):
    running: bool
    dry: bool = Field(description="True for a dry run: previews only, nothing uploaded")
    scope: Optional[str] = Field(None, description="What a partial run covers, like “Movies overlays”; empty for a full run")
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    progress: dict = Field(description="{done, total} titles, percent done and a rough eta_seconds (null until a few titles are done)",
                           examples=[{"done": 40, "total": 120, "percent": 33, "eta_seconds": 95}])
    summary: dict = Field(description="Counts by result: applied, restored, unchanged, skipped, failed",
                          examples=[{"applied": 12, "restored": 1, "unchanged": 90, "skipped": 0, "failed": 0}])
    log: Optional[list[str]] = Field(None, description="Log lines (with ?log=true)")
    results: Optional[list[dict]] = Field(None, description="One row per title touched (with ?results=true)")


class Status(BaseModel):
    version: str
    api: str
    setup_done: bool = Field(description="The setup wizard has been finished")
    applied_once: bool = Field(description="Apply to Silo has been pressed once, so scheduled runs and refreshes can upload")
    run: RunInfo
    schedule: dict = Field(examples=[{"enabled": True, "time": "04:30", "every_hours": 6}])
    overlays: dict = Field(description="{total, enabled}")
    posters_with_overlays: int = Field(description="Silo posters that currently carry a Placarrd overlay")
    placeholders: int = Field(description="Coming-soon placeholders on Silo")
    labels: int = Field(description="Live labels set through the API")
    refreshes_pending: int = Field(description="Webhook and API title refreshes waiting to run")
    sources: dict = Field(description="Each enabled service: {ok, error} from the last run",
                          examples=[{"sonarr": {"ok": True, "error": ""}}])


def run_info(log: bool = False, results: bool = False) -> RunInfo:
    R = engine.RUN
    done, total = (R.get("progress") or [0, 0])[:2]
    pct, eta = engine.pace(R)
    return RunInfo(running=R["running"], dry=bool(R.get("dry")), scope=R.get("scope"), started_at=_iso(R.get("started")),
                   finished_at=_iso(R.get("finished")), progress={"done": done, "total": total, "percent": pct, "eta_seconds": eta},
                   summary=dict(R.get("summary") or {}), log=list(R["log"]) if log else None,
                   results=list(R["results"]) if results else None)


public = APIRouter(tags=["System"])


@public.get("/health", response_model=Health, summary="Is Placarrd up? (no key needed)")
def health():
    """For Uptime Kuma and Docker health checks. Answers 200 while the app is running.
    Use `/status` (with the key) for anything more."""
    return Health(version=__version__, api=API_VERSION)


system = router("System")


@system.get("/status", response_model=Status, summary="Everything at a glance")
def status():
    """Run state, counts and the health of each service, from memory: cheap enough to poll every few
    seconds (for a Homepage widget or a Home Assistant sensor). Use `/connections` to test each service live."""
    cfg = store.load_config()
    errs = engine.RUN.get("sources") or {}
    return Status(
        version=__version__, api=API_VERSION, setup_done=bool(cfg.get("setup_done")),
        applied_once=bool(cfg["schedule"].get("armed")), run=run_info(),
        schedule={k: cfg["schedule"].get(k) for k in ("enabled", "time", "every_hours")},
        overlays={"total": len(cfg["overlays"]), "enabled": sum(1 for o in cfg["overlays"] if o.get("enabled", True))},
        posters_with_overlays=len(store.load_state()), placeholders=len(placeholders.load_state()),
        labels=len(labels.as_rows()), refreshes_pending=webhooks.pending(),
        sources={k: {"ok": k not in errs, "error": errs.get(k, "")} for k, c in cfg["sources"].items() if c.get("enabled")})


class Connection(BaseModel):
    ok: bool
    detail: str = ""


class VersionInfo(BaseModel):
    version: str = Field(description="Placarrd version", examples=["1.0.0"])
    commit: str = Field("", description="Commit the image was built from (empty when run from source)")
    short_commit: str = ""
    built: str = Field("", description="When the image was built (ISO 8601)")
    channel: str = Field(description="release (a v* tag image), main (:latest) or dev (from source)", examples=["main"])
    repo: str = Field(description="GitHub repository updates are checked against", examples=["jake-993/placarrd"])


class UpdateCheck(BaseModel):
    current: VersionInfo
    update_available: bool
    summary: str = Field(description="One line for people", examples=["3 new changes since this build."])
    checked_at: Optional[int] = Field(None, description="Unix time of the check")
    latest_release: Optional[dict[str, Any]] = Field(None, description="version, tag, name, url, published, notes")
    main: Optional[dict[str, Any]] = Field(None, description="For :latest images: behind_by, url, changes (newest first)")
    error: str = ""


@system.get("/version", response_model=VersionInfo, summary="The running version")
def get_version():
    """The version, the commit the image was built from and its channel."""
    return version.info()


@system.get("/updates", response_model=UpdateCheck, summary="Check for a newer version")
def get_updates(force: bool = Query(False, description="Ask GitHub now instead of using the last check (cached 6 hours)")):
    """Asks GitHub whether there's a newer Placarrd: a newer release, or for a `:latest` image the
    pull requests merged since its build. Nothing is installed."""
    return updates.check(force)


@system.get("/connections", response_model=dict[str, Connection], summary="Test every connection now")
def connections():
    """Checks Silo and every enabled service live. Takes a few seconds."""
    cfg = store.load_config()
    out = {"silo": Connection(**ui.test("silo"))}
    for k, c in cfg["sources"].items():
        if c.get("enabled"):
            out[k] = Connection(**ui.test(k))
    return out


@system.post("/connections/{service}/test", response_model=Connection, summary="Test one connection",
             responses={404: {"model": Error}})
def test_connection(service: str):
    """`service`: silo, sonarr, radarr, maintainerr, tautulli, tracearr, tmdb or placeholders.
    Uses the saved settings, even if the service is switched off."""
    return Connection(**ui.test(service))


@system.get("/meta", summary="Fields, rule operators and text formatters")
def meta():
    """Every field an overlay rule or text can use (with its type and source), the rule
    operators and the text formatters. Useful for building overlays through the API."""
    return ui.meta()


@system.post("/key/rotate", summary="Make a new API key",
             responses={409: {"model": Error, "description": "The key is set by PLACARRD_API_KEY"}})
def rotate_key() -> dict:
    """The old key stops working straight away. The new one is in the response and in Settings → API."""
    return {"key": new_key()}


# ------------------------------------------------------------------ Overlays
class Condition(BaseModel):
    model_config = ConfigDict(extra="allow")
    field: str = Field(examples=["sonarr.premiere_in"], description="A field key from /meta")
    op: str = Field(examples=["lte"], description="An operator from /meta (lte, gte, eq, contains, between, exists, true…)")
    value: Any = Field(None, examples=[7])
    value2: Any = Field(None, description="Upper bound for between")


class Active(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"from": "12-01", "to": "12-31"}, {"from": "12-26", "to": "01-02"},
                                                              {"from": "easter-2", "to": "easter+1"}]})
    from_: str = Field(alias="from", description="First day it shows, every year: MM-DD, or easter / easter-N / easter+N "
                                                 "(Easter Sunday moves each year, so it's worked out for the current year)")
    to: str = Field(description="Last day it shows, included. Earlier in the year than from wraps the new year "
                                "(12-26 to 01-02 runs from Boxing Day into January).")


ACTIVE_DOC = ("Only shows between these dates each year, in the server's time zone, on top of the rules. "
              "With dates and no rules it goes on every title it applies to while they last. Leave out or null for all year.")


class Overlay(BaseModel):
    model_config = ConfigDict(extra="allow", json_schema_extra={"examples": [{
        "id": "a1b2c3d4", "name": "Requested", "enabled": True, "slot": "Top", "applies": "both", "match": "all",
        "conditions": [{"field": "api.labels", "op": "contains", "value": "requested"}],
        "layers": [{"type": "text", "text": "{api.text}", "x": 0, "y": 0, "w": 1000, "h": 120}]}]})
    id: str
    name: str
    enabled: bool = True
    slot: str = Field("Main", description="Only the first matching overlay in each slot is used, plus any matching ones linked to it (show_with)")
    show_with: list[str] = Field([], description="Ids of overlays that may still show with this one when they share its slot. Works both ways: listing it on either overlay is enough.")
    applies: Literal["movie", "series", "both"] = "both"
    match: Literal["all", "any"] = Field("all", description="Whether every rule or any rule must match")
    conditions: list[Condition] = []
    layers: list[dict] = Field(description="What it draws, on a 1000×1500 canvas. Easiest made in the designer, then copied. "
                                           "A layer of type border frames a smaller poster: fill, thickness, radius, and top/bottom text boxes "
                                           "{text (new lines with \\n), font, align, uppercase, letter_spacing, line_gap, padding, lines: [{color, size}] per line}.")
    sample: dict = {}
    active: Optional[Active] = Field(None, description=ACTIVE_DOC)
    active_now: Optional[bool] = Field(None, description="Read only: whether today is inside its active dates (true when it has none)")

    @model_validator(mode="before")
    @classmethod
    def _now(cls, v):
        if isinstance(v, dict):
            v = {**v, "active_now": in_season(v.get("active"), Clock(store.load_config()["timezone"]).today)}
        return v


class OverlayIn(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: Optional[str] = Field(None, description="Leave out to get a new one")
    name: str
    enabled: bool = True
    slot: str = "Main"
    show_with: list[str] = Field([], description="Ids of overlays that may still show with this one when they share its slot. Works both ways: listing it on either overlay is enough.")
    applies: Literal["movie", "series", "both"] = "both"
    match: Literal["all", "any"] = "all"
    conditions: list[Condition] = []
    layers: list[dict] = []
    sample: dict = {}
    active: Optional[Active] = Field(None, description=ACTIVE_DOC)


class OverlayPatch(BaseModel):
    model_config = ConfigDict(extra="allow", json_schema_extra={"examples": [{"enabled": False}]})
    name: Optional[str] = None
    enabled: Optional[bool] = None
    slot: Optional[str] = None
    show_with: Optional[list[str]] = None
    applies: Optional[Literal["movie", "series", "both"]] = None
    match: Optional[Literal["all", "any"]] = None
    conditions: Optional[list[Condition]] = None
    layers: Optional[list[dict]] = None
    sample: Optional[dict] = None
    active: Optional[Active] = Field(None, description=ACTIVE_DOC + " Send null to make it all year again.")


class Order(BaseModel):
    ids: list[str] = Field(description="Overlay ids, top first. Any left out keep their order after these.")


ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
overlays = router("Overlays", "/overlays")


def _save_overlays(cfg: dict, ovs: list) -> list:
    cfg["overlays"] = ovs
    store.save_config(ui._validate(cfg))
    ui._cache.pop("rows", None)  # same Silo data, overlays re-picked
    return store.load_config()["overlays"]


def _find_overlay(cfg: dict, oid: str) -> tuple[int, dict]:
    for i, o in enumerate(cfg["overlays"]):
        if o["id"] == oid:
            return i, o
    raise HTTPException(404, "No overlay with that id")


@overlays.get("", response_model=list[Overlay], summary="List overlays, top first")
def list_overlays(enabled: Optional[bool] = Query(None, description="Only enabled (true) or disabled (false) ones"),
                  active_now: Optional[bool] = Query(None, description="Only ones inside their active dates today (true), or outside them (false). "
                                                                       "Overlays without dates count as inside.")):
    cfg = store.load_config()
    today = Clock(cfg["timezone"]).today
    return [o for o in cfg["overlays"] if (enabled is None or bool(o.get("enabled", True)) == enabled)
            and (active_now is None or in_season(o.get("active"), today) == active_now)]


@overlays.get("/presets", response_model=list[Overlay], summary="The starter overlays")
def overlay_presets(seasonal: Optional[bool] = Query(None, description="Only the seasonal pack (true), or only the year-round starters (false)")):
    """The built-in starter designs. POST one to /overlays to add it. The seasonal pack (decorated frames for Christmas,
    New Year, Winter, Valentine's, Easter, Summer holidays and Halloween) comes switched off, each with its own active
    dates: POST /overlays/presets/seasonal adds them all."""
    return [o for o in default_overlays() if seasonal is None or bool(o.get("active")) == seasonal]


@overlays.post("/presets/seasonal", response_model=list[Overlay], status_code=201, summary="Add the seasonal pack",
               responses={400: {"model": Error}})
def add_seasonal_pack(enabled: bool = Query(True, description="Add them switched on. Each still only shows between its own dates."),
                      names: str = Query("", description="Comma-separated preset names to add, such as `Christmas,Halloween`. Empty: the whole pack"),
                      skip_existing: bool = Query(True, description="Leave out any whose name an overlay already has")):
    """Adds the seasonal frames to the bottom of the list, with new ids, so every other overlay draws on top of them.
    They share the Season slot and their dates don't overlap. Returns the overlays added."""
    cfg = store.load_config()
    want = {n.strip().lower() for n in names.split(",") if n.strip()}
    pack = seasonal_overlays(enabled)
    unknown = want - {o["name"].lower() for o in pack}
    if unknown:
        raise HTTPException(400, f"No seasonal preset called {sorted(unknown)[0]}. Try: {', '.join(o['name'] for o in pack)}")
    have = {str(o.get("name", "")).strip().lower() for o in cfg["overlays"]}
    add = [o for o in pack if (not want or o["name"].lower() in want) and not (skip_existing and o["name"].lower() in have)]
    if add:
        _save_overlays(cfg, cfg["overlays"] + add)
    return add


SHARE_BODY = {"requestBody": {"required": True, "content": {"application/json": {"schema": {
    "oneOf": [
        {"type": "object", "title": "Export file", "description": "A .placarrd.json file as it is, from /overlays/export or the designer",
         "properties": {"placarrd": {"type": "integer"}, "name": {"type": "string"}, "overlays": {"type": "array", "items": {"type": "object"}},
                        "assets": {"type": "object", "additionalProperties": {"type": "string"}}}, "required": ["overlays"]},
        {"type": "object", "title": "Share code", "properties": {"code": {"type": "string", "example": "placarrd1:eNqrVspMUbIyNDLQUcrPS1WyUkpMTEpLLlFSSE..."},
                                                                 "pick": {"type": "array", "items": {"type": "integer"}}}, "required": ["code"]},
        {"type": "object", "title": "Link", "description": "A link to a .placarrd.json file or to a page holding a share code (a gist page works too)",
         "properties": {"url": {"type": "string", "example": "https://gist.github.com/someone/0123abcd"},
                        "pick": {"type": "array", "items": {"type": "integer"}}}, "required": ["url"]},
    ]}}}}}


class ShareCode(BaseModel):
    code: str = Field(description="One line of text starting with placarrd1:. Paste it into Import in another Placarrd")
    name: str
    overlays: int = Field(description="How many overlays it holds")
    images: int = Field(description="How many images it carries. Images make a code much longer")
    length: int


class SharePreview(BaseModel):
    name: str = Field(description="The name the set was shared under")
    overlays: list[dict] = Field(description="Its overlays with new ids. `index` is each one's position, for `pick`. Image layers' "
                                             "`asset` is a key of `images`")
    images: dict[str, str] = Field(description="The images it carries, as data: URLs")
    assets: list[str] = []


@overlays.get("/export", summary="Share overlays as a file or a share code",
              response_model=None,
              responses={200: {"model": ShareCode, "description": "format=code: a share code, as here. format=file: a .placarrd.json "
                                                                  "file, the same shape as the Export file body of /overlays/import"},
                         404: {"model": Error}})
def export_overlays(ids: str = Query("", description="Comma-separated overlay ids, in the order to share them. Empty: all of them"),
                    name: str = Query("", description="A name for the set. Default: the overlay's own name for one, else \"Placarrd overlays\""),
                    format: Literal["file", "code"] = Query("file", description="file: a .placarrd.json download. code: a share code to paste")):
    """The same as Share in the designer: the overlays plus the images they use. "Shows with" pairs are kept
    between overlays in the set and dropped for ones left out."""
    return ui.export(ids, name, format)


@overlays.post("/import/preview", response_model=SharePreview, summary="Look inside a shared file, code or link",
               responses={400: {"model": Error}}, openapi_extra=SHARE_BODY)
async def preview_import(request: Request):
    """What a file, share code or link holds, without saving anything. Send `pick` positions from here to
    /overlays/import to import only some of them."""
    return await ui.import_preview(request)


@overlays.post("/import", response_model=list[Overlay], status_code=201, summary="Import a shared file, code or link",
               responses={400: {"model": Error}}, openapi_extra=SHARE_BODY)
async def import_overlays(request: Request,
                          mode: Literal["append", "replace"] = Query("append", description="append: add after the others. replace: swap them all for these"),
                          position: Literal["top", "bottom"] = Query("bottom")):
    """Takes an export file, `{"code": ...}` or `{"url": ...}`, with an optional `pick` list of positions
    (see /overlays/import/preview). Imported overlays get new ids, so importing the same set twice gives two
    copies. Images identical to ones you already have are reused. Returns the imported overlays."""
    got = (await ui.import_overlays(request))["overlays"]
    cfg = store.load_config()
    ovs = got if mode == "replace" else (got + cfg["overlays"] if position == "top" else cfg["overlays"] + got)
    _save_overlays(cfg, ovs)
    return got


@overlays.post("", response_model=Overlay, status_code=201, summary="Add an overlay",
               responses={409: {"model": Error}, 400: {"model": Error}})
def create_overlay(body: OverlayIn, position: Literal["top", "bottom"] = Query("bottom", description="Where it goes in the list")):
    cfg = store.load_config()
    ov = body.model_dump(exclude_none=True, by_alias=True)
    ov["id"] = ov.get("id") or uuid.uuid4().hex[:8]
    if not ID_RE.match(ov["id"]):
        raise HTTPException(400, "Ids are letters, numbers, - and _ only")
    if any(o["id"] == ov["id"] for o in cfg["overlays"]):
        raise HTTPException(409, "An overlay with that id already exists")
    ov["layers"] = [{**l, "id": l.get("id") or uuid.uuid4().hex[:8]} for l in ov["layers"]]
    saved = _save_overlays(cfg, [ov] + cfg["overlays"] if position == "top" else cfg["overlays"] + [ov])
    return next(o for o in saved if o["id"] == ov["id"])


class CopyParts(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"to": None, "layers": ["l1"]}, {"to": "a1b2c3d4", "rules": "all"}]})
    to: Optional[str] = Field(None, description="The overlay to add them to. Leave out for a new overlay, placed just below this one in its slot")
    layers: Union[Literal["all"], list[str], None] = Field(None, description="`all`, or layer ids. Copies keep their size, style and position")
    rules: Union[Literal["all"], list[int], None] = Field(None, description="`all`, or rule positions from 0. A new overlay also takes this one's match and applies settings")


@overlays.post("/{overlay_id}/copy", response_model=Overlay, summary="Copy layers or rules to another overlay, or into a new one",
               responses={404: {"model": Error}, 400: {"model": Error}})
def copy_parts(overlay_id: str, body: CopyParts):
    """Returns the overlay they went to. Nothing else changes on either overlay."""
    cfg = store.load_config()
    i, src = _find_overlay(cfg, overlay_id)
    if body.layers is None and body.rules is None:
        raise HTTPException(400, "Say what to copy: layers, rules or both")
    pick_l = src["layers"] if body.layers in (None, "all") else [l for l in src["layers"] if l.get("id") in body.layers]
    if body.layers is None:
        pick_l = []
    elif isinstance(body.layers, list) and len(pick_l) != len(set(body.layers)):
        raise HTTPException(404, "No layer with one of those ids on this overlay")
    conds = src.get("conditions") or []
    if body.rules is None:
        pick_r = []
    elif body.rules == "all":
        pick_r = list(conds)
    else:
        if any(not 0 <= n < len(conds) for n in body.rules):
            raise HTTPException(404, "No rule at one of those positions on this overlay")
        pick_r = [conds[n] for n in body.rules]
    layers = [{**json.loads(json.dumps(l)), "id": uuid.uuid4().hex[:8]} for l in pick_l]
    rules = json.loads(json.dumps(pick_r))
    if body.to:
        _, to = _find_overlay(cfg, body.to)
        to["layers"] = to["layers"] + layers
        to["conditions"] = [c for c in to.get("conditions") or [] if c.get("field")] + rules
        tid = to["id"]
    else:
        tid = uuid.uuid4().hex[:8]
        new = {"id": tid, "name": f"{src['name']} copy", "enabled": True, "slot": src.get("slot") or "Main",
               "applies": src.get("applies", "both") if rules else "both", "match": src.get("match", "all") if rules else "all",
               "conditions": rules, "layers": layers, "sample": {}}
        cfg["overlays"].insert(i + 1, new)
    saved = _save_overlays(cfg, cfg["overlays"])
    return next(o for o in saved if o["id"] == tid)


@overlays.put("/order", response_model=list[Overlay], summary="Reorder overlays")
def reorder_overlays(body: Order):
    """Higher in the list draws on top, and wins its slot."""
    cfg = store.load_config()
    by = {o["id"]: o for o in cfg["overlays"]}
    unknown = [i for i in body.ids if i not in by]
    if unknown:
        raise HTTPException(404, f"Unknown overlay ids: {', '.join(unknown)}")
    first = list(dict.fromkeys(body.ids))
    return _save_overlays(cfg, [by[i] for i in first] + [o for o in cfg["overlays"] if o["id"] not in first])


@overlays.get("/{overlay_id}", response_model=Overlay, summary="Get one overlay", responses={404: {"model": Error}})
def get_overlay(overlay_id: str):
    return _find_overlay(store.load_config(), overlay_id)[1]


@overlays.put("/{overlay_id}", response_model=Overlay, summary="Replace an overlay", responses={404: {"model": Error}})
def replace_overlay(overlay_id: str, body: OverlayIn):
    cfg = store.load_config()
    i, _ = _find_overlay(cfg, overlay_id)
    cfg["overlays"][i] = {**body.model_dump(exclude_none=True, by_alias=True), "id": overlay_id}
    return _save_overlays(cfg, cfg["overlays"])[i]


@overlays.patch("/{overlay_id}", response_model=Overlay, summary="Change part of an overlay",
                responses={404: {"model": Error}})
def patch_overlay(overlay_id: str, body: OverlayPatch):
    """Send only what changes, for example `{"enabled": false}` to switch one off."""
    cfg = store.load_config()
    i, ov = _find_overlay(cfg, overlay_id)
    cfg["overlays"][i] = {**ov, **body.model_dump(exclude_unset=True, by_alias=True), "id": overlay_id}
    return _save_overlays(cfg, cfg["overlays"])[i]


@overlays.delete("/{overlay_id}", status_code=204, summary="Delete an overlay",
                 responses={404: {"model": Error}, 409: {"model": Error, "description": "It's the last overlay"}})
def delete_overlay(overlay_id: str):
    """Posters that carry it get their original back on the next run."""
    cfg = store.load_config()
    i, _ = _find_overlay(cfg, overlay_id)
    if len(cfg["overlays"]) == 1:
        raise HTTPException(409, "Placarrd needs at least one overlay. Disable it instead.")
    _save_overlays(cfg, cfg["overlays"][:i] + cfg["overlays"][i + 1:])
    return Response(status_code=204)


def _slot(ov: dict) -> str:
    return (ov.get("slot") or "Main").strip().lower()


@overlays.get("/{overlay_id}/preview", summary="Draw one overlay on a poster, alone or with others", responses={**JPEG, 404: {"model": Error}})
def preview_overlay(overlay_id: str,
                    content_id: str = Query("sample:series", description="A Silo title id, or sample:series / sample:movie"),
                    with_: str = Query("", alias="with", description="Other overlays to draw with it, to check how they line up: "
                                       "`auto` for the ones this title gets now, or overlay ids separated by commas. "
                                       "Ones in the same slot as this overlay are left out, since only one of them shows on a poster, unless the two are set to show together (show_with). Switched-off overlays are left out too. Empty: this overlay alone")):
    """Uses that title's real data when it's a Silo title, and sample values otherwise. Overlays higher in the list draw on top. Nothing is uploaded."""
    cfg = store.load_config()
    _, ov = _find_overlay(cfg, overlay_id)
    fields, row = dict(SAMPLES), None
    if not content_id.startswith("sample:"):
        ui._plan()
        row = ui.cached_row(content_id)
        if row:
            fields = row["fields"]
    want = {w.strip() for w in with_.split(",") if w.strip()}
    if "auto" in want:
        want = set(row["overlays"]) if row else set()
    unknown = want - {o["id"] for o in cfg["overlays"]}
    if unknown:
        raise HTTPException(404, f"No overlay with id {sorted(unknown)[0]}")
    chosen = [o for o in cfg["overlays"] if o["id"] == overlay_id or (o["id"] in want and o.get("enabled", True) and (_slot(o) != _slot(ov) or paired(o, ov)))]
    layers = engine.layers_for(chosen)
    return Response(render_to_jpeg(ui._clean_poster(content_id), layers, fields, quality=88), media_type="image/jpeg")


class TextSize(BaseModel):
    layer: str = Field(description="Id of the text layer (border lines get <border id>-<n>)")
    text: str = Field(examples=["LEAVING SOON"])
    font_size: float = Field(description="Final size on the 1000x1500 canvas, after shrink-to-fit")
    tv_px: float = Field(description="About how tall that is, in pixels, on a 1080p TV home-screen row")
    readable: bool = Field(description=f"At least {TV_MIN_FONT} units: readable from across a room")


class Readability(BaseModel):
    readable: bool = Field(description="Every line of text is big enough")
    min_font_size: float = Field(TV_MIN_FONT, description="The size each line should reach")
    tv_card_px: int = Field(TV_CARD_PX, description="Poster width assumed for a TV row, on a 1080p screen")
    texts: list[TextSize]


@overlays.get("/{overlay_id}/readability", response_model=Readability, summary="Check an overlay's text is big enough to read on a TV")
def overlay_readability(overlay_id: str, content_id: str = Query("sample:series", description="A Silo title id, or sample:series / sample:movie")):
    """Posters on a TV are small and far away. This lists each line of text the overlay draws, with its final size,
    and flags lines too small to read from across a room. Uses that title's real data when it's a Silo title (text
    that fills from a field can come out longer, and shrink to fit), and sample values otherwise."""
    cfg = store.load_config()
    _, ov = _find_overlay(cfg, overlay_id)
    fields = dict(SAMPLES)
    if not content_id.startswith("sample:"):
        ui._plan()
        row = ui.cached_row(content_id)
        if row:
            fields = row["fields"]
    texts = readability(engine.layers_for([ov]), fields)
    return Readability(readable=all(t["readable"] for t in texts), texts=[TextSize(**t) for t in texts])


# ------------------------------------------------------------------ Library
class Label(BaseModel):
    name: str = Field(examples=["requested"])
    text: str = Field("", examples=["Requested by Sam"])
    expires_at: Optional[str] = Field(None, description="ISO time, or null for never")
    set_at: Optional[str] = None


class Applied(BaseModel):
    overlays: list[str] = Field(description="Names of the overlays on the poster in Silo now")
    applied_at: Optional[str] = None


class Title(BaseModel):
    content_id: str = Field(description="Silo's id for the title")
    kind: Literal["movie", "series"]
    title: Optional[str] = None
    year: Optional[int] = None
    ids: dict = Field({}, description="tmdb_id, tvdb_id, imdb_id where Silo knows them")
    sources: list[str] = Field(description="Services that have data for this title")
    overlays: list[str] = Field(description="Ids of the overlays it gets now (applied on the next run)")
    applied: Optional[Applied] = Field(None, description="What's on its poster in Silo now; null for the original")
    labels: list[Label] = []
    fields: Optional[dict] = Field(None, description="Every field value for the title (with fields=true, always on one title)")


class Page(BaseModel):
    total: int
    offset: int
    limit: int
    items: list[Title]
    errors: dict = Field(description="Services that couldn't be read for this list")


class RefreshResult(BaseModel):
    status: str = Field(examples=["Queued"])
    title: str


library = router("Library", "/library")


def _title(row: dict, state: dict, with_fields: bool) -> Title:
    st = state.get(row["content_id"])
    ids = row.get("ids") or {}
    labs = labels.for_title(row["content_id"], row["kind"], ids)
    return Title(content_id=row["content_id"], kind=row["kind"], title=row.get("title"),
                 year=row["year"] if isinstance(row.get("year"), int) else None, ids=ids,
                 sources=row.get("sources") or [], overlays=row.get("overlays") or [],
                 applied=Applied(overlays=st.get("overlays") or [], applied_at=st.get("applied")) if st else None,
                 labels=[Label(**labels.describe(n, l)) for n, l in sorted(labs.items())],
                 fields=row["fields"] if with_fields else None)


def _rows(refresh: bool = False) -> list[dict]:
    return ui._plan(refresh)


@library.get("", response_model=Page, summary="List titles on Silo", responses={502: {"model": Error}})
def list_titles(
        kind: Optional[Literal["movie", "series"]] = None,
        q: Optional[str] = Query(None, description="Search titles"),
        overlay: Optional[str] = Query(None, description="Only titles that get this overlay id"),
        has_overlay: Optional[bool] = Query(None, description="Only titles that get (true) or don't get (false) any overlay"),
        label: Optional[str] = Query(None, description="Only titles with this label"),
        tmdb_id: Optional[str] = None, tvdb_id: Optional[str] = None, imdb_id: Optional[str] = None,
        fields: bool = Query(False, description="Include every field value"),
        refresh: bool = Query(False, description="Re-read Silo and every service first (slow). Otherwise the list is up to 10 minutes old."),
        limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0)):
    rows = _rows(refresh)
    want = {k: v for k, v in (("tmdb_id", tmdb_id), ("tvdb_id", tvdb_id), ("imdb_id", imdb_id)) if v}
    if kind:
        rows = [r for r in rows if r["kind"] == kind]
    if q:
        rows = [r for r in rows if q.lower() in str(r.get("title") or "").lower()]
    if overlay:
        rows = [r for r in rows if overlay in r["overlays"]]
    if has_overlay is not None:
        rows = [r for r in rows if bool(r["overlays"]) == has_overlay]
    if label:
        rows = [r for r in rows if label in (r["fields"].get("api.labels") or [])]
    if want:
        rows = [r for r in rows if all(str((r.get("ids") or {}).get(k)) == v for k, v in want.items())]
    state = store.load_state()
    return Page(total=len(rows), offset=offset, limit=limit, items=[_title(r, state, fields) for r in rows[offset:offset + limit]],
                errors=ui.plan_errors())


def _row(content_id: str) -> dict:
    row = next((r for r in _rows() if r["content_id"] == content_id), None)
    if not row:
        raise HTTPException(404, "No title with that id on Silo (the list is up to 10 minutes old: try /library?refresh=true)")
    return row


@library.get("/{content_id}", response_model=Title, summary="Get one title, with all its fields",
             responses={404: {"model": Error}, 502: {"model": Error}})
def get_title(content_id: str):
    return _title(_row(content_id), store.load_state(), True)


@library.get("/{content_id}/poster", summary="Its clean poster (no overlay)", responses={**JPEG, 404: {"model": Error}})
def title_poster(content_id: str, w: int = Query(0, ge=0, le=600, description="Width for a thumbnail (16-600). 0: full size")):
    return ui.poster(content_id, w)


@library.get("/{content_id}/preview", summary="Its poster with the overlays it gets now",
             responses={**JPEG, 404: {"model": Error}})
def title_preview(content_id: str):
    """Drawn live from the current overlays and data. Nothing is uploaded."""
    row = _row(content_id)
    by_id = {o["id"]: o for o in store.load_config()["overlays"]}
    layers = engine.layers_for([by_id[i] for i in row["overlays"] if i in by_id])
    return Response(render_to_jpeg(ui._clean_poster(content_id), layers, row["fields"], quality=88), media_type="image/jpeg")


def _queue(kind: str, ids: dict, title: str, why: str) -> RefreshResult:
    cfg = store.load_config()
    if not cfg["silo"].get("url"):
        raise HTTPException(409, "Silo isn't set up yet")
    if not cfg["schedule"].get("armed"):
        raise HTTPException(409, "Press Apply to Silo once in Placarrd before posters can be updated")
    ev = webhooks.enqueue(kind, ids, title, why)
    return RefreshResult(status=ev["status"], title=title)


def _silo_item(content_id: str) -> tuple[str, dict, str]:
    """A title's kind, provider ids and name: from the cached list, else straight from Silo."""
    row = ui.cached_row(content_id)
    if row is None:
        cfg = store.load_config()
        if not cfg["silo"].get("url"):
            raise HTTPException(409, "Silo isn't set up yet")
        try:
            it = engine.silo_client(cfg).get_item(content_id)
        except Exception as e:
            raise HTTPException(502, f"Couldn't read Silo: {engine.short_error(e)}")
        if not it:
            raise HTTPException(404, "No title with that id on Silo")
        kind = "movie" if str(it.get("type") or it.get("kind") or it.get("media_type") or "").lower() in ("movie", "film") else "series"
        row = {"kind": kind, "ids": engine._ids(it), "title": it.get("title")}
    if not row.get("ids"):
        raise HTTPException(422, "Silo has no TMDB, TVDB or IMDb id for this title, so it can only be updated by a full run")
    return row["kind"], row["ids"], row.get("title") or content_id


@library.post("/{content_id}/refresh", response_model=RefreshResult, status_code=202, summary="Update one title's poster now",
              responses={404: {"model": Error}, 409: {"model": Error}, 422: {"model": Error}, 502: {"model": Error}})
def refresh_title(content_id: str):
    """Re-checks this title's rules and uploads its poster if it changed, within a few seconds, without a full run.
    Progress shows in Settings → Webhooks → Recent and in `/webhooks`."""
    kind, ids, title = _silo_item(content_id)
    return _queue(kind, ids, title, "Refresh")


class TitleRef(BaseModel):
    kind: Literal["movie", "series"]
    tmdb_id: Optional[str] = None
    tvdb_id: Optional[str] = None
    imdb_id: Optional[str] = None
    title: Optional[str] = Field(None, description="Only used in the log")


titles = router("Library", "/titles")


@titles.post("/refresh", response_model=RefreshResult, status_code=202, summary="Update a title by TMDB, TVDB or IMDb id",
             responses={409: {"model": Error}, 422: {"model": Error}})
def refresh_by_id(body: TitleRef):
    """For tools that don't know Silo's ids (Overseerr, Maintainerr, scripts). If Silo hasn't scanned the title yet,
    it's tried again after 2, 10 and 30 minutes."""
    ids = {k: v for k, v in (("tmdb_id", body.tmdb_id), ("tvdb_id", body.tvdb_id), ("imdb_id", body.imdb_id)) if v}
    if not ids:
        raise HTTPException(422, "Give a tmdb_id, tvdb_id or imdb_id")
    return _queue(body.kind, ids, body.title or ", ".join(f"{k} {v}" for k, v in ids.items()), "Refresh")


# ------------------------------------------------------------------ Labels
class LabelIn(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"text": "Requested by Sam", "expires_in_days": 14}]})
    text: str = Field("", max_length=200, description="Shown with {api.text} or {api.text.<name>}")
    expires_in_days: Optional[float] = Field(None, gt=0, description="Remove it after this many days")
    expires_at: Optional[datetime] = Field(None, description="Or remove it at this time (ISO 8601)")


class LabelRow(Label):
    target: str = Field(description="cid:<Silo id>, or <kind>:<provider>_id:<id> such as movie:tmdb_id:603")


class LabelResult(BaseModel):
    label: Optional[Label] = None
    removed: int = 0
    refresh: str = Field(description="Queued, or why the poster wasn't refreshed (it changes on the next run then)")


label_routes = router("Labels")
NAME_DOC = "Lower-case letters, numbers and _, up to 40 characters"
Kind = Literal["movie", "series"]
Provider = Literal["tmdb", "tvdb", "imdb"]


def _label_name(name: str) -> str:
    if not labels.NAME_RE.match(name):
        raise HTTPException(422, f"Label names: {NAME_DOC.lower()}")
    return name


def _expiry(body: LabelIn) -> Optional[float]:
    if body.expires_at:
        at = body.expires_at if body.expires_at.tzinfo else body.expires_at.replace(tzinfo=timezone.utc)
        return at.timestamp()
    if body.expires_in_days:
        return time.time() + body.expires_in_days * 86400
    return None


def _try_refresh(fn) -> str:
    try:
        return fn().status
    except HTTPException as e:
        return f"Not refreshed: {e.detail}"


@label_routes.get("/labels", response_model=list[LabelRow], summary="Every label")
def list_labels(name: Optional[str] = None):
    return [r for r in labels.as_rows() if not name or r["name"] == name]


@label_routes.put("/library/{content_id}/labels/{name}", response_model=LabelResult, summary="Label a Silo title",
                  responses={422: {"model": Error}})
def put_title_label(content_id: str, name: str, body: LabelIn,
                    refresh: bool = Query(True, description="Update the poster now rather than on the next run")):
    l = labels.put(labels.content_target(content_id), _label_name(name), body.text, _expiry(body))
    return LabelResult(label=Label(**labels.describe(name, l)),
                       refresh=_try_refresh(lambda: refresh_title(content_id)) if refresh else "Not refreshed")


@label_routes.delete("/library/{content_id}/labels/{name}", response_model=LabelResult, summary="Remove a label from a Silo title")
def delete_title_label(content_id: str, name: str, refresh: bool = True):
    n = labels.delete(labels.content_target(content_id), name)
    return LabelResult(removed=n, refresh=_try_refresh(lambda: refresh_title(content_id)) if refresh and n else "Not refreshed")


@label_routes.delete("/library/{content_id}/labels", response_model=LabelResult, summary="Remove every label from a Silo title")
def clear_title_labels(content_id: str, refresh: bool = True):
    n = labels.delete(labels.content_target(content_id))
    return LabelResult(removed=n, refresh=_try_refresh(lambda: refresh_title(content_id)) if refresh and n else "Not refreshed")


def _by_id_refresh(kind: str, provider: str, value: str):
    return lambda: refresh_by_id(TitleRef(kind=kind, **{labels.PROVIDERS[provider]: value}))


@label_routes.put("/titles/{kind}/{provider}/{value}/labels/{name}", response_model=LabelResult,
                  summary="Label a title by TMDB, TVDB or IMDb id", responses={422: {"model": Error}})
def put_id_label(kind: Kind, provider: Provider, value: str, name: str, body: LabelIn, refresh: bool = True):
    """For example `PUT /titles/movie/tmdb/603/labels/requested` with `{"text": "Requested by Sam"}`.
    Works before the title is on Silo: the label is there when it arrives."""
    l = labels.put(labels.title_target(kind, provider, value), _label_name(name), body.text, _expiry(body))
    return LabelResult(label=Label(**labels.describe(name, l)),
                       refresh=_try_refresh(_by_id_refresh(kind, provider, value)) if refresh else "Not refreshed")


@label_routes.delete("/titles/{kind}/{provider}/{value}/labels/{name}", response_model=LabelResult,
                     summary="Remove a label from a title by id")
def delete_id_label(kind: Kind, provider: Provider, value: str, name: str, refresh: bool = True):
    n = labels.delete(labels.title_target(kind, provider, value), name)
    return LabelResult(removed=n, refresh=_try_refresh(_by_id_refresh(kind, provider, value)) if refresh and n else "Not refreshed")


# ------------------------------------------------------------------ Runs
class RunReq(BaseModel):
    dry: bool = Field(False, description="Previews only: nothing is uploaded")
    force: bool = Field(False, description="Re-upload every poster, even unchanged ones")
    kind: Optional[Literal["movie", "series"]] = Field(
        None, description="Only Movies (`movie`) or only Shows (`series`). Leave out for both")
    overlay: Optional[str] = Field(
        None, description="Only the titles one overlay touches, by its id: titles it matches now, and titles "
                          "whose poster still carries it. Their posters are drawn with every overlay they get")


runs = router("Runs", "/runs")


@runs.get("/current", response_model=RunInfo, summary="The current or last run")
def current_run(log: bool = Query(False, description="Include the log"), results: bool = Query(False, description="Include one row per title")):
    return run_info(log, results)


@runs.post("", response_model=RunInfo, status_code=202, summary="Start a run (all titles, one kind, or one overlay)",
           responses={409: {"model": Error, "description": "A run is already going"},
                      400: {"model": Error, "description": "That kind is switched off in Settings"},
                      404: {"model": Error, "description": "No overlay with that id"}})
def start_run(body: RunReq, bg: BackgroundTasks):
    """Applies overlays to every title on Silo, or with `kind` or `overlay` only to some of them
    (a partial run leaves placeholders and collections alone). The first real run also switches on
    scheduled runs and refreshes, as pressing Apply to Silo does. Poll `/runs/current` for progress."""
    ui.start_run(ui.RunReq(dry=body.dry, force=body.force, kind=body.kind, overlay=body.overlay), bg)
    return run_info()


@runs.post("/cancel", response_model=RunInfo, status_code=202, summary="Stop the current run or restore",
           responses={409: {"model": Error, "description": "Nothing is running, or it's a collections sync"}})
def cancel_run():
    """Titles already being worked on finish (a few seconds); the rest are left for the next run.
    Poll `/runs/current` until `running` is false."""
    ui.cancel_run()
    return run_info()


@runs.post("/restore", response_model=RunInfo, status_code=202, summary="Put every original poster back",
           responses={409: {"model": Error}})
def restore_all(bg: BackgroundTasks):
    """Uploads the clean backup of every poster that has an overlay. Overlays come back on the next
    run unless you disable them or switch scheduled runs off first."""
    ui.restore(bg)
    return run_info()


# ------------------------------------------------------------------ Settings
SETTING_KEYS = ("silo", "schedule", "timezone", "webhooks", "palette")
settings = router("Settings")


def _public_settings() -> dict:
    cfg = store.public_config()
    out = {k: cfg[k] for k in SETTING_KEYS if k in cfg}
    out["webhooks"] = {"enabled": cfg["webhooks"].get("enabled", True)}
    out["sources"] = cfg["sources"]
    return out


@settings.get("/settings", summary="Every setting (keys masked)")
def get_settings() -> dict:
    """Silo, schedule, time zone, webhooks on/off, the colour palette and every service. Overlays are under /overlays."""
    return _public_settings()


@settings.patch("/settings", summary="Change settings",
                openapi_extra={"requestBody": {"content": {"application/json": {"schema": {"type": "object"}, "example": {
                    "schedule": {"time": "03:00", "every_hours": 4}, "sources": {"tmdb": {"enabled": True, "api_key": "…"}}}}}}})
async def patch_settings(request: Request) -> dict:
    """Send only what changes; each section is merged into the saved one. Sections: silo, schedule, timezone,
    webhooks ({enabled}), palette and sources ({sonarr: {...}, radarr: {...}}). A key sent as •••••••• is kept."""
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(400, "Not valid JSON")
    if not isinstance(body, dict):
        raise HTTPException(400, "Send an object")
    unknown = set(body) - set(SETTING_KEYS) - {"sources"}
    if unknown:
        raise HTTPException(400, f"Unknown settings: {', '.join(sorted(unknown))}. Overlays are changed under /overlays.")
    cfg = store.load_config()
    for k, v in body.items():
        if k == "sources":
            if not isinstance(v, dict) or any(s not in cfg["sources"] or not isinstance(c, dict) for s, c in v.items()):
                raise HTTPException(400, f"sources must map service names ({', '.join(cfg['sources'])}) to objects")
            for s, c in v.items():
                cfg["sources"][s].update(c)
        elif isinstance(cfg.get(k), dict):
            if not isinstance(v, dict):
                raise HTTPException(400, f"“{k}” must be an object")
            cfg[k].update({kk: vv for kk, vv in v.items() if not (k == "schedule" and kk == "armed")})
        else:
            cfg[k] = v
    store.save_config(ui._validate(cfg))
    ui._cache.clear()
    return _public_settings()


class Service(BaseModel):
    key: str
    name: str
    about: str
    help: str
    enabled: bool
    settings: dict = Field(description="Its saved settings (keys masked)")
    setting_info: list[dict] = Field(description="What each setting is: {key, label, type, default}, plus "
                                     "choices ([value, label] pairs) for type choice")


@settings.get("/services", response_model=list[Service], summary="Every service Placarrd can read from")
def services():
    cfg = store.public_config()
    return [Service(key=s["key"], name=s["name"], about=s["about"], help=s["help"],
                    enabled=bool(cfg["sources"].get(s["key"], {}).get("enabled")), settings=cfg["sources"].get(s["key"], {}),
                    setting_info=[{"key": k, "label": lab, "type": t, "default": d,
                                   **({"choices": s["choices"][k]} if k in s.get("choices", {}) else {})}
                                  for k, lab, t, d in s["settings"]])
            for s in SOURCES]


# ------------------------------------------------------------------ Placeholders
class PlaceholderRow(BaseModel):
    key: str = Field(examples=["movie:603"])
    title: Optional[str] = None
    year: Optional[int] = None
    kind: Optional[str] = None
    release: Optional[str] = None
    release_type: Optional[str] = None


ph = router("Placeholders", "/placeholders")


@ph.get("", response_model=list[PlaceholderRow], summary="Placeholders on Silo now, soonest first")
def list_placeholders():
    return ui.list_placeholders()


class LivePlay(BaseModel):
    content_id: str
    title: Optional[str] = None
    at: str


class PlaceholderLive(BaseModel):
    mode: str = Field(description="live: Silo's events socket tells Placarrd the moment a play ends. "
                      "polling: Silo's playback history is read every 15 seconds instead. "
                      "retrying: the connection to Silo failed and is being tried again. off: switched off.")
    detail: str = Field("", description="Why it's polling or retrying, when there's a reason")
    since: Optional[str] = None
    cleared: int = Field(0, description="Plays cleared this way since Placarrd started")
    last: Optional[LivePlay] = None


@ph.get("/live", response_model=PlaceholderLive, summary="How placeholder plays are being cleared")
def placeholders_live():
    """When someone plays a placeholder, its watched mark and resume point are cleared as soon as
    the play ends (setting `sources.placeholders.instant_unwatch`, on by default)."""
    return live.status()


TrailerQuality = Literal["360p", "480p", "720p", "1080p", "best"]


class TrailerTitle(BaseModel):
    key: str = Field(examples=["movie:603"])
    title: Optional[str] = None
    state: Literal["done", "failed", "waiting"] = Field(description="done: the real trailer is in place. failed: it couldn't be "
                                                        "downloaded (why says why; tried again the next day). waiting: not tried yet.")
    quality: Optional[str] = Field(None, description="The quality setting the trailer in place was downloaded at")
    height: Optional[int] = Field(None, examples=[720], description="Its actual height in pixels, when known")
    want: Optional[str] = Field(None, description="The quality last asked for. Differs from quality while a swap to the new setting is pending or failed")
    why: Optional[str] = None
    tried: Optional[str] = None


class Trailers(BaseModel):
    enabled: bool = Field(description="Whether placeholders use the real trailer (setting `sources.placeholders.trailers`)")
    quality: TrailerQuality = Field(description="Preferred size (setting `sources.placeholders.trailer_quality`). The largest one up to "
                                    "it is used, or the smallest above it when a trailer doesn't come that small. best takes the largest there is")
    choices: list[str] = Field(examples=[["360p", "480p", "720p", "1080p", "best"]])
    can_join: bool = Field(description="ffmpeg is available. YouTube only serves 360p as one file; without ffmpeg every quality falls back to it")
    per_run: int = Field(description="How many trailers are downloaded (or swapped to a new quality) each run")
    titles: list[TrailerTitle] = Field(description="Every placeholder and where its trailer stands, soonest first")


class TrailersPatch(BaseModel):
    enabled: Optional[bool] = None
    quality: Optional[TrailerQuality] = Field(None, description="Trailers already downloaded at another quality are swapped a few each run")


def _trailers() -> Trailers:
    c = store.load_config()["sources"].get("placeholders") or {}
    rows = []
    for k, v in sorted(placeholders.load_state().items(), key=lambda kv: kv[1].get("release") or "9999"):
        tr = v.get("trailer_state") or {}
        state = tr.get("state") if tr.get("state") in ("done", "failed") else "waiting"
        rows.append(TrailerTitle(key=k, title=v.get("title"), state=state,
                                 quality=tr.get("quality", "360p") if state == "done" else None, height=tr.get("height"),
                                 want=tr.get("want"), why=tr.get("why"),
                                 tried=datetime.fromtimestamp(tr["tried"], timezone.utc).isoformat() if tr.get("tried") else None))
    return Trailers(enabled=bool(c.get("trailers")), quality=placeholders.trailer_quality(c), choices=list(placeholders.TRAILER_QUALITIES),
                    can_join=bool(placeholders.find_ffmpeg()), per_run=placeholders.TRAILERS_PER_RUN, titles=rows)


@ph.get("/trailers", response_model=Trailers, summary="Trailer settings and where each placeholder's trailer stands")
def get_trailers():
    """Placeholders can swap their stock clip for the title's real trailer from YouTube, at a preferred quality."""
    return _trailers()


@ph.patch("/trailers", response_model=Trailers, summary="Turn trailers on or off, or choose their quality")
def patch_trailers(body: TrailersPatch):
    """Send only what changes. The same settings are `trailers` and `trailer_quality` under
    `sources.placeholders` in PATCH /settings."""
    cfg = store.load_config()
    c = cfg["sources"].setdefault("placeholders", {})
    if body.enabled is not None:
        c["trailers"] = body.enabled
    if body.quality is not None:
        c["trailer_quality"] = body.quality
    store.save_config(ui._validate(cfg))
    return _trailers()


@ph.delete("", summary="Delete every placeholder", responses={409: {"model": Error}})
def remove_placeholders() -> dict:
    """Switch placeholders off in /settings first, or they're made again on the next run."""
    return ui.remove_placeholders()


# ------------------------------------------------------------------ Webhooks
class WebhookInfo(BaseModel):
    enabled: bool
    sonarr_path: str = Field(description="Put the Placarrd address in front, e.g. http://placarrd:7272")
    radarr_path: str
    pending: int = Field(description="Title refreshes waiting to run (webhooks and API)")
    events: list[dict] = Field(description="The latest events, newest first: {at, app, event, title, status}")


hooks = router("Webhooks", "/webhooks")


@hooks.get("", response_model=WebhookInfo, summary="Webhook addresses and recent events")
def webhook_info():
    tok = webhooks.ensure_token()
    return WebhookInfo(enabled=bool((store.load_config().get("webhooks") or {}).get("enabled", True)),
                       sonarr_path=f"/api/webhook/sonarr?token={tok}", radarr_path=f"/api/webhook/radarr?token={tok}",
                       pending=webhooks.pending(), events=[{**e, "at": _iso(e["at"])} for e in webhooks.EVENTS])


@hooks.post("/token", response_model=WebhookInfo, summary="Make new webhook addresses")
def webhook_token():
    """The old addresses stop working: paste the new ones into Sonarr and Radarr."""
    webhooks.new_token()
    return webhook_info()


# ------------------------------------------------------------------ Images
class Asset(BaseModel):
    name: str
    width: int
    height: int


images = router("Images", "/images")


@images.get("", response_model=list[str], summary="List images (yours, then the ones that ship with Placarrd)")
def list_images():
    return ui.list_assets()


@images.post("", response_model=Asset, status_code=201, summary="Upload an image",
             openapi_extra={"requestBody": {"content": {"multipart/form-data": {"schema": {
                 "type": "object", "required": ["file"], "properties": {"file": {"type": "string", "format": "binary"}}}}}}},
             responses={400: {"model": Error}, 413: {"model": Error}})
async def upload_image(request: Request):
    """Multipart form with a `file` field. Stored as PNG (under 8 MB). Use its name in an image layer's `asset`."""
    return await ui.upload_asset(request)


@images.get("/{name}", summary="Get an image", responses={**PNG, 404: {"model": Error}})
def get_image(name: str):
    return ui.get_asset(name)


@images.delete("/{name}", status_code=204, summary="Delete an image",
                responses={404: {"model": Error}, 409: {"model": Error, "description": "It ships with Placarrd"}})
def delete_image(name: str):
    ui.delete_asset(name)
    return Response(status_code=204)


# ------------------------------------------------------------------ Backup
backup = router("Backup", "/backup")


@backup.get("", summary="Back up everything",
            responses={200: {"content": {"application/json": {}}, "description": "A placarrd-backup.json file"}})
def make_backup(secrets_: bool = Query(False, alias="secrets", description="Include service API keys (keep the file safe)")):
    """Settings, overlays, images and labels in one file, for moving to a new install or keeping a copy.
    Poster backups and the API key aren't included."""
    cfg = store.load_config() if secrets_ else store.public_config()
    cfg = {k: v for k, v in cfg.items() if k != "api"}
    cfg["webhooks"] = {k: v for k, v in cfg["webhooks"].items() if k != "token"}
    imgs = {f.name: base64.b64encode(f.read_bytes()).decode() for f in sorted(store.assets_dir().glob("*.png"))}
    body = {"placarrd_backup": 1, "version": __version__, "created": datetime.now(timezone.utc).isoformat(),
            "config": cfg, "images": imgs, "labels": labels.load()}
    return Response(json.dumps(body, indent=2), media_type="application/json",
                    headers={"Content-Disposition": 'attachment; filename="placarrd-backup.json"'})


@backup.post("", summary="Restore a backup", responses={400: {"model": Error}},
             openapi_extra={"requestBody": {"content": {"application/json": {"schema": {"type": "object"}}}}})
async def restore_backup(request: Request) -> dict:
    """Replaces settings, overlays and labels with the file's, and adds its images (same-named ones are overwritten).
    Keys left masked in the file keep their current values. The API key and webhook addresses don't change."""
    from PIL import Image
    import io
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(400, "That isn't a Placarrd backup")
    if not isinstance(body, dict) or body.get("placarrd_backup") != 1 or not isinstance(body.get("config"), dict):
        raise HTTPException(400, "That isn't a Placarrd backup")
    cfg = ui._validate(body["config"])
    n = 0
    for name, b64 in (body.get("images") or {}).items():
        if not ui.ASSET_RE.match(str(name)):
            continue
        try:
            im = Image.open(io.BytesIO(base64.b64decode(b64)))
            im.load()
        except Exception:
            continue
        im.convert("RGBA").save(store.assets_dir() / name, "PNG")
        n += 1
    store.save_config(cfg)
    if isinstance(body.get("labels"), dict):
        with labels._lock:
            store._write(labels.FILE, body["labels"])
    ui._cache.clear()
    return {"ok": True, "overlays": len(cfg["overlays"]), "images": n, "labels": len(labels.as_rows())}


# ------------------------------------------------------------------ wiring
for r in (public, system, overlays, library, titles, label_routes, runs, settings, ph, hooks, images, backup):
    api.include_router(r)

# Features with their own router plug in here, with the key check and error docs added.
from . import collections_api  # noqa: E402
api.include_router(collections_api.router, dependencies=[Depends(require_key)], responses=ERRORS)
api.include_router(collections_api.block_router, dependencies=[Depends(require_key)], responses=ERRORS)
