"""A fake Silo + Sonarr on one port, for local testing and screenshots."""
import io, math, random, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
from fastapi import FastAPI, Form, UploadFile, File, Request
from fastapi.responses import JSONResponse, Response
from PIL import Image, ImageDraw, ImageFont, ImageFilter
import uvicorn

FONTS = Path(__file__).resolve().parent.parent / "fonts"
UPLOADS = Path("/tmp/mock-uploads"); UPLOADS.mkdir(exist_ok=True)
now = datetime.now(timezone.utc)
D = lambda d, h=2: (now.replace(hour=h, minute=0, second=0, microsecond=0) + timedelta(days=d)).strftime("%Y-%m-%dT%H:%M:%SZ")

# title, palette, status scenario
SHOWS = [
 ("The Quiet Hours", ((18,32,44),(196,120,70)), [(3,1,D(5))], "continuing"),
 ("Northline", ((10,24,30),(90,170,170)), [(2,1,D(-6),True),(2,2,D(1))], "continuing"),
 ("Paper Kingdoms", ((40,16,20),(220,170,90)), [(1,1,D(-3),True),(1,2,D(4))], "continuing"),
 ("Low Tide", ((14,20,36),(120,140,210)), [(4,9,D(-5),True),(4,10,D(2),False,"season")], "continuing"),
 ("Ironwood", ((26,22,14),(170,140,80)), [(5,10,D(-2),True,"series")], "ended"),
 ("Glass Harbour", ((22,14,30),(200,120,180)), [(2,5,D(-4),True),(2,6,D(3))], "continuing"),
 ("Station Eleven-B", ((12,12,12),(230,90,60)), [(3,1,D(74))], "continuing"),
 ("Wild Acre", ((16,26,14),(150,190,90)), [], "ended"),
 ("Cold Open", ((30,30,34),(200,200,210)), [(6,8,D(-120),True)], "continuing"),
 ("Halfway House", ((36,20,10),(240,150,60)), [(2,1,D(1))], "continuing"),
]

# Public-domain films, so screenshots can show real posters (tests/fixtures/posters, see CREDITS.md there).
MOVIES = [
 ("The General", ((20,26,30),(200,170,120))),
 ("Safety Last!", ((12,10,24),(150,110,230))),
 ("The Cabinet of Dr. Caligari", ((30,22,10),(230,160,70))),
 ("His Girl Friday", ((28,12,12),(220,80,60))),
 ("Charade", ((14,22,26),(120,190,200))),
 ("Plan 9 from Outer Space", ((18,24,14),(170,200,120))),
]
MOVIE_INFO = {  # title: (year, original language, poster file)
 "The General": (1926, "en", "the-general"), "Safety Last!": (1923, "en", "safety-last"),
 "The Cabinet of Dr. Caligari": (1920, "de", "caligari"), "His Girl Friday": (1940, "en", "his-girl-friday"),
 "Charade": (1963, "en", "charade"), "Plan 9 from Outer Space": (1957, "en", "plan-9"),
}
# On the mock Trakt list but not in the library: Radarr's lookup knows them
LOOKUP = {7001: ("Detour", 1945, "detour"), 7002: ("Carnival of Souls", 1962, "carnival-of-souls"),
          7003: ("Night of the Living Dead", 1968, "night-of-the-living-dead"), 7100: ("Nosferatu", 1922, "nosferatu")}
PD = Path(__file__).resolve().parent / "fixtures" / "posters"

from functools import lru_cache

@lru_cache(maxsize=64)
def poster(i):
    title, (bg, fg), *_ = (SHOWS + MOVIES)[i]
    art = PD / f"{MOVIE_INFO.get(title, (0, '', ''))[2]}.jpg"
    if i >= len(SHOWS) and art.is_file():
        b = io.BytesIO(); Image.open(art).convert("RGB").resize((1000, 1500), Image.LANCZOS).save(b, "JPEG", quality=90); return b.getvalue()
    rnd = random.Random(i)
    img = Image.new("RGB", (1000, 1500), bg)
    d = ImageDraw.Draw(img)
    for k in range(9):
        r = rnd.randint(120, 520); x = rnd.randint(-100, 1100); y = rnd.randint(0, 1100)
        c = tuple(int(bg[j] + (fg[j]-bg[j]) * (0.25 + 0.5*k/9)) for j in range(3))
        (d.ellipse if k % 2 else d.rectangle)((x-r, y-r//(1+k%3), x+r, y+r), fill=c)
    img = img.filter(ImageFilter.GaussianBlur(28))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 1050, 1000, 1500), fill=tuple(max(0, v - 8) for v in bg))
    size = 120
    while True:
        f = ImageFont.truetype(str(FONTS/"Inter-Black.otf"), size)
        if f.getlength(title.upper()) < 860: break
        size -= 4
    d.text((500, 1250), title.upper(), font=f, fill=(240, 234, 222), anchor="ms")
    d.text((500, 1310), "SERIES" if i < len(SHOWS) else "A FILM", font=ImageFont.truetype(str(FONTS/"Inter-SemiBold.otf"), 26), fill=tuple(fg), anchor="ms")
    b = io.BytesIO(); img.save(b, "JPEG", quality=90); return b.getvalue()

import os
SCALE = int(os.environ.get("MOCK_SCALE", "0"))  # add this many extra shows and films for load tests
if SCALE:
    rnd = random.Random(7)
    for k in range(SCALE):
        SHOWS.append((f"Show {k:05d}", ((20, 20, 30), (rnd.randint(60, 240), rnd.randint(60, 240), 120)),
                      [(rnd.randint(1, 6), rnd.choice([1, 2, 5]), D(rnd.randint(-40, 60)), rnd.random() > .3)], rnd.choice(["continuing", "ended"])))
        MOVIES.append((f"Film {k:05d}", ((20, 20, 30), (120, rnd.randint(60, 240), rnd.randint(60, 240)))))

CACHE = {}
VERSIONS = [  # what Silo's probe reports for a file
    {"file_id": "1", "library_id": "films", "file_size": 1, "resolution": "2160p", "dynamic_range": "dolby_vision",
     "atmos": True, "codec_audio": "truehd", "audio_channels": 8, "codec_video": "hevc"},
    {"file_id": "2", "library_id": "films", "file_size": 1, "resolution": "1080p", "dynamic_range": "sdr",
     "atmos": False, "codec_audio": "eac3", "audio_channels": 6, "codec_video": "h264"},
    {"file_id": "3", "library_id": "films", "file_size": 1, "resolution": "2160p", "dynamic_range": "hdr10",
     "atmos": False, "codec_audio": "dts", "audio_channels": 6, "codec_video": "hevc"},
]
app = FastAPI()

@app.get("/api/v1/health")
def health(): return {"ok": True}

@app.get("/api/v2/admin/catalog/items")
def items(request: Request, type: str | None = None, limit: int = 50, cursor: str | None = None, content_ids: str | None = None):
    if not request.headers.get("authorization", "").startswith("Bearer "): return Response(status_code=401)
    start = int(cursor or 0)
    if content_ids:
        both = items(request, "series", 100000).get("items", []) + items(request, "movie", 100000).get("items", [])
        return {"items": [i for i in both if i["content_id"] == content_ids], "page": {"has_more": False}}
    if type == "movie":
        rows = [{"content_id": f"c{len(SHOWS)+i:05d}", "type": "movie", "title": m[0], "year": MOVIE_INFO.get(m[0], (2021 + i % 5,))[0],
                 "tmdb_id": 5000 + i, "poster_url": f"/art/c{len(SHOWS)+i:05d}.jpg?w=300&sig=x",
                 "added_at": D(-[2, 40, 3, 90, 60, 15][i % 6]), "library_ids": ["films"],
                 "genres": ["Drama", "Thriller"][i % 2:], "rating_imdb": [7.1, 8.3, 6.4, 8.0, 7.7, 5.9][i % 6],
                 "rating_rt_critic": [62, 94, 48, 88, 79, 31][i % 6], "versions": [VERSIONS[i % len(VERSIONS)]],
                 "original_language": MOVIE_INFO.get(m[0], (0, ["en", "fr", "en", "ko", "en", "es"][i % 6]))[1]} for i, m in enumerate(MOVIES)]
    elif type == "episode":  # two episodes per show, quality from the same rotation as movies
        rows = [{"content_id": f"e{i:05d}{e}", "type": "episode", "series_id": f"c{i:05d}", "season_number": 1,
                 "episode_number": e, "versions": [VERSIONS[(i + 1) % len(VERSIONS)]]} for i, _ in enumerate(SHOWS) for e in (1, 2)]
    else:
        rows = [{"content_id": f"c{i:05d}", "type": "series", "title": s[0], "year": 2019 + i % 6,
                 "tvdb_id": 1000 + i, "tmdb_id": 3000 + i, "poster_url": f"/art/c{i:05d}.jpg?w=300&sig=x", "library_ids": ["tv"],
                 "original_language": ["en", "en", "da", "en", "en", "ja", "en", "sv", "en", "en"][i % 10],
                 "show_status": "ended" if s[3] == "ended" else "continuing",
                 "added_at": D(-[400, 300, 3, 200, 500, 100, 250, 700, 5, 365][i % 10])} for i, s in enumerate(SHOWS)]
    page = rows[start:start + limit]
    more = start + limit < len(rows)
    return {"items": page, "page": {"has_more": more, "next_cursor": str(start + limit) if more else None}}

@app.get("/art/{cid}.jpg")
def art(cid: str, w: int = 0):
    """Silo's admin catalog links the 300 px card copy (?w=300); the viewer catalog can ask for the original."""
    i = int(cid[1:]) % 16 if SCALE else int(cid[1:])
    data = CACHE[cid] if cid in CACHE else poster(i)
    if w:
        im = Image.open(io.BytesIO(data)).convert("RGB")
        b = io.BytesIO(); im.resize((w, round(im.height * w / im.width)), Image.LANCZOS).save(b, "JPEG", quality=85); data = b.getvalue()
    return Response(data, media_type="image/jpeg")

@app.get("/api/v2/admin/items/{cid}/images")
def item_images(cid: str, limit: int = 50, cursor: str = ""):
    cur = "upload://abc" if cid in CACHE else f"tmdb://poster/{cid}.jpg"
    return {"current": {"poster_url": cur}, "page": {"has_more": False},
            "items": [{"type": "poster", "provider_id": "tmdb", "original_url": f"tmdb://poster/{cid}.jpg", "url": f"/art/{cid}.jpg?w=342",
                       "width": 1000, "height": 1500, "language": "en"},
                      {"type": "backdrop", "provider_id": "tmdb", "original_url": f"tmdb://backdrop/{cid}.jpg", "url": "", "width": 1920, "height": 1080}]}

@app.post("/api/v2/admin/items/{cid}/images/apply")
async def item_image_apply(cid: str, request: Request):
    if os.environ.get("MOCK_APPLY_FAILS"):  # as some Silo servers answer for every title
        return JSONResponse({"type": "https://siloserver.org/docs/api/v2/problems/internal_error", "title": "Internal error",
                             "status": 500, "detail": "An unexpected error occurred."}, status_code=500)
    body = await request.json()
    if not str(body.get("original_url", "")).startswith("tmdb://poster/"): return JSONResponse({"detail": "unknown image"}, status_code=422)
    CACHE.pop(cid, None)  # the provider's own poster again
    return {"content_id": cid, "stored_path": f"artwork/{cid}/poster.jpg", "thumbhash": ""}

@app.get("/tmdb-images/{file}")
def tmdb_image(file: str):
    """Stands in for image.tmdb.org/t/p/original (PLACARRD_TMDB_IMAGES points here in tests)."""
    cid = file.rsplit(".", 1)[0]
    i = int(cid[1:]) % 16 if SCALE else int(cid[1:])
    return Response(poster(i), media_type="image/jpeg")

@app.get("/api/v2/catalog/items/{cid}")
def viewer_item(cid: str, request: Request, image_size: str = ""):
    if not request.headers.get("x-profile-id"): return JSONResponse({"detail": "X-Profile-Id is required"}, status_code=422)
    return {"content_id": cid, "poster_url": f"/art/{cid}.jpg?sig=x" + ("" if image_size == "original" else "&w=300")}

@app.post("/api/v2/admin/items/{cid}/images/upload")
async def upload(cid: str, type: str = Form(...), image: UploadFile = File(...)):
    data = await image.read()
    CACHE[cid] = data
    (UPLOADS / f"{cid}.jpg").write_bytes(data)
    return {"ok": True}

# watch state, for placeholder play clearing
UNWATCHED = []

LIBS = [{"id": "tv", "name": "Shows", "type": "series"}, {"id": "films", "name": "Movies", "type": "movie"}]
COLS, MEMBERS = {}, {}

@app.get("/api/v2/libraries")
def libraries(): return {"items": LIBS, "page": {"has_more": False}}

@app.get("/api/v2/admin/collections")
def admin_cols(): return {"items": [dict(c, item_count=len(MEMBERS.get(k, []))) for k, c in COLS.items()], "groups": []}

def _as_silo(body: dict) -> dict:
    # as Silo: management_source/key only stick for its own managed modes; slugs default to the title
    body = dict(body)
    if body.get("management_mode") not in ("section", "template_bundle"):
        body.pop("management_source", None); body.pop("management_key", None)
    return body

def _new_col(body: dict, **extra):
    if any(c["title"].casefold() == body["title"].casefold() for c in COLS.values()):
        return None
    cid = str(max([int(k) for k in COLS] + [0]) + 1)
    want = body.get("slug") or re.sub(r"[^a-z0-9]+", "-", body["title"].lower()).strip("-")
    slug, n, taken = want, 1, {c.get("slug") for c in COLS.values()}
    while slug in taken:
        n += 1; slug = f"{want}-{n}"
    COLS[cid] = {"id": cid, "visibility": "visible", **_as_silo(body), "slug": slug, **extra}
    return cid

NAME_TAKEN = {"title": "Unprocessable Entity", "detail": "Another collection in Movies already has this name"}

@app.post("/api/v2/admin/collections")
async def create_col(request: Request):
    cid = _new_col(await request.json())
    if not cid:
        return JSONResponse(NAME_TAKEN, status_code=422)
    MEMBERS[cid] = []
    return JSONResponse(COLS[cid], status_code=201)

@app.post("/api/v2/admin/collections/import/{kind}")
async def import_col(kind: str, request: Request):
    body = await request.json(); body.pop("slug", None)
    cid = _new_col(body, source=kind)
    if not cid:
        return JSONResponse(NAME_TAKEN, status_code=422)
    MEMBERS[cid] = ["c00001", "c00002"]
    return JSONResponse({"collection": COLS[cid]}, status_code=201)

@app.patch("/api/v2/admin/collections/{cid}")
async def patch_col(cid: str, request: Request):
    COLS[cid].update(_as_silo(await request.json())); return COLS[cid]

@app.delete("/api/v2/admin/collections/{cid}")
def delete_col(cid: str):
    COLS.pop(cid, None); MEMBERS.pop(cid, None); return Response(status_code=204)

@app.get("/api/v2/admin/collections/{cid}/items")
def col_items(cid: str, limit: int = 50, cursor: str | None = None):
    return {"items": [{"collection_id": cid, "media_item_id": m, "position": i} for i, m in enumerate(MEMBERS[cid])], "page": {"has_more": False}}

@app.put("/api/v2/admin/collections/{cid}/items/order")
async def order_col(cid: str, request: Request):
    MEMBERS[cid] = (await request.json())["ordered_ids"]; return {"ok": True}

@app.put("/api/v2/admin/collections/{cid}/items/{item}")
async def add_item(cid: str, item: str, request: Request):
    body = await request.json() if (await request.body()) else {}
    if not isinstance(body.get("position"), int):  # as Silo: position is required
        return JSONResponse({"title": "Unprocessable Entity", "detail": "expected required property position to be present"}, status_code=422)
    if item not in MEMBERS[cid]: MEMBERS[cid].insert(body["position"], item)
    return Response(status_code=204)

POSTERS = {}

@app.put("/api/v2/admin/collections/{cid}/poster")
async def col_poster(cid: str, request: Request):
    form = await request.form()
    if "image" not in form:
        return JSONResponse({"detail": "image or source_url required"}, status_code=422)
    POSTERS[cid] = await form["image"].read()
    COLS[cid]["poster_url"] = f"/mock/collection-poster/{cid}"
    return COLS[cid]

@app.get("/mock/collection-poster/{cid}")
def col_poster_get(cid: str):
    return Response(POSTERS.get(cid, b""), media_type="image/jpeg")

@app.delete("/api/v2/admin/collections/{cid}/image")
def col_image_delete(cid: str, type: str):
    POSTERS.pop(cid, None); COLS.get(cid, {}).pop("poster_url", None)
    return Response(status_code=204)

@app.delete("/api/v2/admin/collections/{cid}/items/{item}")
def del_item(cid: str, item: str):
    if item in MEMBERS[cid]: MEMBERS[cid].remove(item)
    return Response(status_code=204)

SECTIONS = {
    "s1": {"id": "s1", "scope": "home", "section_type": "continue_watching", "title": "Continue Watching", "enabled": True, "featured": False},
    "s2": {"id": "s2", "scope": "home", "section_type": "next_up", "title": "Next Up", "enabled": True, "featured": False},
    "s3": {"id": "s3", "scope": "home", "section_type": "recently_added", "title": "Recently Added in Shows", "enabled": True, "featured": True},
    "s4": {"id": "s4", "scope": "home", "section_type": "trending", "title": "Trending worldwide", "enabled": False, "featured": False},
    "s5": {"id": "s5", "scope": "library", "library_id": "films", "section_type": "recently_added", "title": "Recently Added", "enabled": True, "featured": False},
}
ORDER = {"home": ["s1", "s2", "s3", "s4"], "library:films": ["s5"], "library:tv": []}

def _okey(scope, library_id): return "home" if scope == "home" else f"library:{library_id}"

@app.get("/api/v2/admin/sections")
def sections(scope: str = "home", library_id: str | None = None):
    ids = ORDER.get(_okey(scope, library_id), [])
    return {"items": [SECTIONS[i] for i in ids]}

@app.get("/api/v2/admin/sections/order")
def sections_order(scope: str = "home", library_id: str | None = None):
    return {"scope": scope, "library_id": library_id, "ordered_ids": ORDER.get(_okey(scope, library_id), [])}

@app.put("/api/v2/admin/sections/order")
async def put_sections_order(request: Request, scope: str = "home", library_id: str | None = None):
    ORDER[_okey(scope, library_id)] = (await request.json())["ordered_ids"]
    return {"ok": True}

@app.post("/api/v2/admin/sections")
async def create_section(request: Request):
    body = await request.json(); sid = f"s{len(SECTIONS) + 100}"
    if body.get("featured"):
        for x in SECTIONS.values():
            if _okey(x["scope"], x.get("library_id")) == _okey(body["scope"], body.get("library_id")): x["featured"] = False
    SECTIONS[sid] = {"id": sid, **body}; ORDER.setdefault(_okey(body["scope"], body.get("library_id")), []).append(sid)
    return SECTIONS[sid]

@app.patch("/api/v2/admin/sections/{sid}")
async def patch_section(sid: str, request: Request):
    body = await request.json(); x = SECTIONS[sid]
    if body.get("featured"):
        for y in SECTIONS.values():
            if _okey(y["scope"], y.get("library_id")) == _okey(x["scope"], x.get("library_id")): y["featured"] = False
    x.update(body); return x

@app.delete("/api/v2/admin/sections/{sid}")
def delete_section(sid: str):
    x = SECTIONS.pop(sid, None)
    if x: ORDER[_okey(x["scope"], x.get("library_id"))].remove(sid)
    return Response(status_code=204)

@app.get("/api/v2/profiles")
def profiles(): return {"items": [{"id": "p2", "name": "Kids", "is_child": True}, {"id": "p1", "name": "Main", "is_primary": True}]}

@app.get("/api/v2/admin/playback-history")
def playback_history(media_item_id: str = "", series_id: str = "", completed: str = "all", limit: int = 50, ended_after: str = ""):
    rows = [{"user_id": "1", "profile_id": "p1", "media_item_id": media_item_id or "ep", "ended_at": D(-1)},
            {"user_id": "2", "profile_id": "q9", "media_item_id": media_item_id or "ep", "ended_at": D(0)}]
    return {"items": [r for r in rows if not ended_after or r["ended_at"] > ended_after], "page": {"has_more": False}}

@app.delete("/api/v2/watched/{cid}", status_code=204)
def unwatched(cid: str, request: Request):
    UNWATCHED.append((cid, request.headers.get("x-profile-id"), request.headers.get("authorization")))

@app.get("/mock/unwatched")
def list_unwatched(): return UNWATCHED

@app.post("/api/v2/admin/users/{uid}/impersonate")
def impersonate(uid: str): return {"access_token": f"imp-{uid}", "refresh_token": "r", "expires_in": 900}

@app.post("/api/v2/auth/impersonation/end", status_code=204)
def end_imp(): return None

@app.get("/sonarr/api/v3/tag")
def stags(): return [{"id": 1, "label": "4k"}, {"id": 2, "label": "kids"}]

@app.get("/sonarr/api/v3/series")
def series():
    return [{"id": i + 1, "title": s[0], "tvdbId": 1000 + i, "tmdbId": 3000 + i, "status": s[3], "tags": [1] if i in (1, 3) else [],
             "network": "Channel 4", "genres": ["Drama"], "monitored": True, "firstAired": D(-900),
             "seasons": [{"seasonNumber": n} for n in range(0, 7)], "statistics": {"episodeFileCount": 10}} for i, s in enumerate(SHOWS)] + [
        # not on Silo yet: gets a coming-soon placeholder
        {"id": 99, "title": "Brightwater", "year": 2027, "tvdbId": 1999, "tmdbId": 3999, "status": "upcoming", "monitored": True,
         "firstAired": D(16), "seasons": [{"seasonNumber": 1}], "statistics": {"episodeFileCount": 0}, "tags": [], "genres": []}]

@app.get("/radarr/api/v3/tag")
def rtags(): return [{"id": 1, "label": "4k"}]

@app.get("/radarr/api/v3/movie")
def movies():
    return [{"id": i + 1, "title": m[0], "tmdbId": 5000 + i, "imdbId": f"tt9{i:06d}", "tags": [1] if i in (0, 2) else [],
             "monitored": True, "hasFile": True, "studio": "Northern Pictures", "genres": ["Drama"], "certification": "15",
             "runtime": 110, "added": D(-[2, 40, 3, 90, 60, 15][i % 6]), "inCinemas": D(-200), "digitalRelease": D([-20, -100, 5, -300, -45, -10][i % 6]),
             "movieFile": {"quality": {"quality": {"name": "Bluray-2160p" if i in (0, 2) else "WEBDL-1080p", "resolution": 2160 if i in (0, 2) else 1080}}}}
            for i, m in enumerate(MOVIES)] + [
        {"id": 99, "title": "The Lantern Road", "year": 2027, "tmdbId": 5999, "monitored": True, "hasFile": False,
         "youTubeTrailerId": "xyz", "inCinemas": D(-20), "digitalRelease": D(9), "tags": [], "genres": []}]

@app.get("/maintainerr/api/collections")
def mcols():
    return [{"id": 1, "title": "Leaving soon", "isActive": True, "deleteAfterDays": 30, "arrAction": 0, "type": 1,
             "media": [{"tmdbId": 5003, "addDate": D(-24)}, {"tmdbId": 5004, "addDate": D(-10)}]},
            {"id": 2, "title": "Review", "isActive": True, "deleteAfterDays": 30, "arrAction": 4, "type": 1,
             "media": [{"tmdbId": 5005, "addDate": D(-29)}]}]

@app.get("/tautulli/api/v2")
def tautulli(cmd: str, stat_id: str = "", rating_key: str = ""):
    if cmd == "get_home_stats":
        rows = [{"rating_key": "m1", "users_watched": 5, "total_plays": 9}] if stat_id == "popular_movies" else [{"rating_key": "s7", "users_watched": 3, "total_plays": 14}]
        return {"response": {"result": "success", "data": {"stat_id": stat_id, "rows": rows}}}
    guids = {"m1": ["tmdb://5001"], "s7": ["tvdb://1007"]}.get(rating_key, [])
    return {"response": {"result": "success", "data": {"guids": guids}}}

@app.get("/tracearr/api/v2/public/history")
def history(cursor: str | None = None):
    rows = []
    plays = [(5000, "movie", ["u1", "u2", "u3", "u4"]), (5002, "movie", ["u1", "u2"]), (None, "episode", ["u1", "u2", "u3", "u5", "u6"]),
             (5001, "movie", ["u3"])]
    for tm, mt, users in plays:
        for u in users:
            if mt == "movie":
                rows.append({"media_type": "movie", "media": {"tmdb_id": tm, "type": "movie"}, "user_id": u, "started_at": D(-1)})
            else:
                rows.append({"media_type": "episode", "show": {"tvdb_id": 1005, "tmdb_id": 3005}, "user_id": u, "started_at": D(-2)})
    return {"data": rows, "meta": {"nextCursor": None}}

@app.get("/tmdb/3/trending/{media}/{window}")
def trending(media: str, window: str, page: int = 1):
    if page > 1: return {"results": []}
    return {"results": [{"id": 5002}, {"id": 9999}, {"id": 5005}] if media == "movie" else [{"id": 3001}, {"id": 3006}]}

@app.get("/sonarr/api/v3/calendar")
def calendar():
    out = []
    for i, s in enumerate(SHOWS):
        for e in s[2]:
            sn, en, air, *rest = e
            out.append({"seriesId": i + 1, "seasonNumber": sn, "episodeNumber": en, "airDateUtc": air,
                        "hasFile": rest[0] if rest else False, "finaleType": rest[1] if len(rest) > 1 else None})
    return out

# ---- Radarr/Sonarr lookups and adds, for list collections' missing titles
ADDED = []

@app.get("/pd/{name}.jpg")
def pd_poster(name: str):
    f = PD / f"{name}.jpg"
    return Response(f.read_bytes(), media_type="image/jpeg") if f.is_file() and "/" not in name else Response(status_code=404)

@app.get("/radarr/api/v3/movie/lookup/tmdb")
def r_lookup_tmdb(tmdbId: int, request: Request):
    m = next((m for m in movies() if m.get("tmdbId") == tmdbId), None)
    if m: return {**m}
    title, year, art = LOOKUP.get(tmdbId, (f"Movie {tmdbId}", 2025, ""))
    base = str(request.base_url).rstrip("/")
    return {"title": title, "year": year, "tmdbId": tmdbId, "digitalRelease": D(-400),
            "images": [{"coverType": "poster", "remoteUrl": f"{base}/pd/{art}.jpg"}] if art and (PD / f"{art}.jpg").is_file() else []}

@app.get("/radarr/api/v3/movie/lookup/imdb")
def r_lookup_imdb(imdbId: str): return Response(status_code=404)

@app.get("/radarr/api/v3/movie/lookup")
def r_lookup(term: str = ""): return []

@app.get("/radarr/api/v3/qualityprofile")
@app.get("/sonarr/api/v3/qualityprofile")
def qprofiles(): return [{"id": 4, "name": "HD-1080p"}, {"id": 6, "name": "Ultra-HD"}]

@app.get("/radarr/api/v3/rootfolder")
def r_roots(): return [{"path": "/movies", "freeSpace": 10 ** 12}]

@app.get("/sonarr/api/v3/rootfolder")
def s_roots(): return [{"path": "/tv", "freeSpace": 10 ** 12}]

@app.post("/radarr/api/v3/movie")
async def r_add(request: Request):
    b = await request.json(); ADDED.append(("movie", b.get("title"))); return {**b, "id": 900 + len(ADDED)}

@app.get("/sonarr/api/v3/series/lookup")
def s_lookup(term: str = ""):
    if term.startswith("tvdb:"):
        t = int(term[5:]); return [{"title": f"Show {t}", "year": 2024, "tvdbId": t, "tmdbId": t + 2000}]
    return []

@app.post("/sonarr/api/v3/series")
async def s_add(request: Request):
    b = await request.json(); ADDED.append(("series", b.get("title"))); return {**b, "id": 900 + len(ADDED)}

@app.get("/mock/added")
def mock_added(): return ADDED

@app.get("/radarr/api/v3/movie/{mid}")
def movie(mid: int):
    m = next((m for m in movies() if m["id"] == mid), None)
    return m if m else Response(status_code=404)

@app.get("/sonarr/api/v3/series/{sid}")
def one_series(sid: int):
    s = next((s for s in series() if s["id"] == sid), None)
    return s if s else Response(status_code=404)

@app.get("/sonarr/api/v3/episode")
def episodes(seriesId: int):
    return [e for e in calendar() if e["seriesId"] == seriesId]

# ---- list sources (base addresses point here in tests: trakt base_url, seerr url)
def _tmovie(i, tmdb=None):
    if i < len(MOVIES):
        year, lang, _ = MOVIE_INFO.get(MOVIES[i][0], (2021 + i % 5, "en", ""))
        return {"title": MOVIES[i][0], "year": year, "ids": {"tmdb": tmdb or 5000 + i}, "language": lang}
    title, year, _ = LOOKUP.get(tmdb, (f"Elsewhere {i}", 2021 + i % 5, ""))
    return {"title": title, "year": year, "ids": {"tmdb": tmdb or 5000 + i}, "language": "en"}

@app.get("/trakt/movies/{chart}")
def trakt_movies(chart: str, page: int = 1):
    if page > 1: return []
    picks = [(2, None), (90, 7001), (0, None), (1, None), (3, None)]
    return [{"watchers": 50 - k, "movie": _tmovie(i, t)} for k, (i, t) in enumerate(picks)]

@app.get("/trakt/shows/{chart}")
def trakt_shows(chart: str, page: int = 1):
    if page > 1: return []
    return [{"watchers": 40 - k, "show": {"title": SHOWS[i][0] if i < len(SHOWS) else f"Elsewhere show {i}", "year": 2020,
             "ids": {"tvdb": 1000 + i, "tmdb": 3000 + i}}} for k, i in enumerate([1, 80, 5, 3, 81])]

@app.get("/seerr/api/v1/request")
def seerr_requests(skip: int = 0, take: int = 20):
    people = [{"id": 1, "displayName": "Sam"}, {"id": 2, "displayName": "Alex"}, {"id": 3, "username": "jo"}]
    reqs = [(0, "movie", 5001, None), (1, "tv", 3002, 1002), (0, "tv", 3006, 1006), (2, "movie", 5003, None),
            (1, "movie", 7100, None), (0, "movie", 5005, None), (2, "tv", 3009, 1009), (1, "tv", 3999, 1999)]
    res = [{"id": k, "status": 2, "type": t, "media": {"tmdbId": tm, "tvdbId": tv, "mediaType": t}, "requestedBy": people[p]}
           for k, (p, t, tm, tv) in enumerate(reqs)]
    return {"pageInfo": {"pages": 1, "pageSize": take, "results": len(res), "page": 1}, "results": res[skip:skip + take]}

@app.get("/seerr/api/v1/request/count")
def seerr_count(): return {"total": 8}

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]) if len(sys.argv) > 1 else 9100, log_level="warning")
