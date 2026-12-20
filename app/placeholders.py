"""Coming-soon placeholders.

Silo only lists what's on disk, so for every monitored Radarr movie and Sonarr show
that's due soon but not downloaded yet, Placarrd writes a short video into a
placeholder folder that Silo also scans:

    <movies folder>/Title (2027) {tmdb-123}/Title (2027) {tmdb-123} {edition-Coming Soon}.mp4
    <shows folder>/Title (2027) {tvdb-456}/Specials/Title S00E01 - Coming Soon.mp4

Once Silo has scanned it, it's an ordinary title, so overlays decorate its poster
(the `placeholder.*` fields). When Radarr or Sonarr has the real file, the
placeholder folder is deleted again.

Safety: Placarrd only ever deletes folders it recorded in placeholders.json *and*
that still hold its marker file, and only inside the configured roots.
"""
from __future__ import annotations

import json
import logging
import re
import shutil
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from . import store
from .sources import Clock, Index, _get, _session, _ts

log = logging.getLogger("placarrd")

CLIP = Path(__file__).resolve().parent / "assets" / "coming-soon.mp4"
MARKER = ".placarrd-placeholder"
STATE = "placeholders.json"
TRAILERS_PER_RUN = 3
TRAILER_RETRY_DAYS = 1
TRAILER_QUALITIES = ("360p", "480p", "720p", "1080p", "best")
TRAILER_DEFAULT = "720p"

LABELS = {"cinema": "In cinemas", "digital": "On digital", "physical": "On disc", "premiere": "Premieres"}


# ------------------------------------------------------------------ state
def load_state() -> dict:
    st = store._read(STATE, {})
    return st if isinstance(st, dict) else {}


def save_state(st: dict) -> None:
    with store._lock:
        store._write(STATE, st)


# ------------------------------------------------------------------ naming
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f{}]')


def clean_name(s: str) -> str:
    s = _BAD.sub("", str(s or "")).strip().rstrip(". ")
    return re.sub(r"\s+", " ", s)[:120] or "Untitled"


def folder_name(item: dict) -> str:
    base = clean_name(item["title"])
    if item.get("year"):
        base += f" ({item['year']})"
    tag = "tmdb" if item["kind"] == "movie" else "tvdb"
    return f"{base} {{{tag}-{item['id']}}}"


def video_path(root: Path, item: dict) -> Path:
    folder = root / folder_name(item)
    if item["kind"] == "movie":
        return folder / f"{folder_name(item)} {{edition-Coming Soon}}.mp4"
    return folder / "Specials" / f"{clean_name(item['title'])} S00E01 - Coming Soon.mp4"


# ------------------------------------------------------------------ what's wanted
def _pick_date(dates: list[tuple[str, datetime]], clock: Clock, days_ahead: int, include_released: bool):
    """The next release on or after today, if it's inside the window.
    Returns (wanted, release iso or None, release type or None)."""
    upcoming = sorted(((clock.days(t), kind, t) for kind, t in dates if t and clock.days(t) >= 0), key=lambda x: x[0])
    if upcoming:
        d, kind, t = upcoming[0]
        return d <= days_ahead, t.isoformat(), kind
    has_past = any(t for _, t in dates)
    return include_released and has_past, None, None


def wanted_movies(c: dict, radarr: dict, clock: Clock) -> dict:
    s = _session({"X-Api-Key": radarr["api_key"]})
    base = radarr["url"].rstrip("/")
    days, rel = int(c.get("days_ahead") or 90), bool(c.get("include_released"))
    out = {}
    for m in _get(s, f"{base}/api/v3/movie"):
        if not m.get("monitored") or m.get("hasFile") or not m.get("tmdbId"):
            continue
        dates = [("digital", _ts(m.get("digitalRelease")))]  # placeholders are for when it can be watched at home
        if c.get("include_cinema"):
            dates.append(("cinema", _ts(m.get("inCinemas"))))
        ok, when, kind = _pick_date(dates, clock, days, rel)
        if not ok:
            continue
        key = f"movie:{m['tmdbId']}"
        out[key] = {"kind": "movie", "id": str(m["tmdbId"]), "title": m.get("title"), "year": m.get("year"),
                    "ids": {"tmdb_id": str(m["tmdbId"]), **({"imdb_id": m["imdbId"]} if m.get("imdbId") else {})},
                    "release": when, "release_type": kind, "trailer": {"youtube": m.get("youTubeTrailerId"), "tmdb": m.get("tmdbId"), "tmdb_kind": "movie"}}
    return out


def wanted_shows(c: dict, sonarr: dict, clock: Clock) -> dict:
    s = _session({"X-Api-Key": sonarr["api_key"]})
    base = sonarr["url"].rstrip("/")
    days, rel = int(c.get("days_ahead") or 90), bool(c.get("include_released"))
    out = {}
    for sr in _get(s, f"{base}/api/v3/series"):
        stats = sr.get("statistics")
        if not sr.get("monitored") or not sr.get("tvdbId") or not isinstance(stats, dict):
            continue
        if stats.get("episodeFileCount", 0) > 0:
            continue  # it's on the server already; the season overlays cover it
        first = _ts(sr.get("firstAired"))
        if not first and sr.get("status") == "upcoming":
            first = _ts(sr.get("nextAiring"))
        ok, when, kind = _pick_date([("premiere", first)], clock, days, rel)
        if not ok:
            continue
        key = f"series:{sr['tvdbId']}"
        ids = {"tvdb_id": str(sr["tvdbId"])}
        if sr.get("tmdbId"):
            ids["tmdb_id"] = str(sr["tmdbId"])
        if sr.get("imdbId"):
            ids["imdb_id"] = sr["imdbId"]
        out[key] = {"kind": "series", "id": str(sr["tvdbId"]), "title": sr.get("title"), "year": sr.get("year"),
                    "ids": ids, "release": when, "release_type": kind, "trailer": {"tmdb": sr.get("tmdbId"), "tmdb_kind": "tv"}}
    return out


def _roots(c: dict) -> dict:
    return {"movie": Path(c.get("movies_dir") or "/placeholders/movies"),
            "series": Path(c.get("tv_dir") or "/placeholders/tv")}


def _arr(cfg: dict, key: str) -> dict | None:
    a = cfg["sources"].get(key) or {}
    return a if a.get("enabled") and a.get("url") and a.get("api_key") else None


def gather_wanted(cfg: dict) -> tuple[dict, set, dict]:
    """({key: item}, kinds we know the full answer for, {source: error})."""
    c = cfg["sources"].get("placeholders") or {}
    clock = Clock(cfg["timezone"])
    wanted, known, errors = {}, set(), {}
    for kind, src, on, fn in (("movie", "radarr", c.get("movies", True), wanted_movies),
                              ("series", "sonarr", c.get("shows", True), wanted_shows)):
        arr = _arr(cfg, src)
        if not c.get("enabled") or not on or not arr:
            known.add(kind)  # switched off: none of this kind are wanted
            continue
        try:
            wanted.update(fn(c, arr, clock))
            known.add(kind)
        except Exception as e:
            from .engine import short_error
            errors[src] = short_error(e)  # can't tell what's due: keep what's there
    if c.get("enabled"):  # titles list collections are missing (missing.py)
        from . import missing
        for key, item in missing.placeholder_wanted(cfg).items():
            if key in wanted:
                wanted[key]["reason"] = item["reason"]
            else:
                wanted[key] = item
    return wanted, known, errors


# ------------------------------------------------------------------ files
def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def remove_folder(folder: Path, roots: dict) -> bool:
    """Delete a placeholder folder, but only one we made, inside a placeholder root."""
    folder = Path(folder)
    if not any(_inside(folder, r) and folder.resolve() != r.resolve() for r in roots.values()):
        log.warning("not removing %s: outside the placeholder folders", folder)
        return False
    if not folder.exists():
        return True
    if not (folder / MARKER).is_file():
        log.warning("not removing %s: no Placarrd marker in it", folder)
        return False
    shutil.rmtree(folder)
    return True


def write_placeholder(root: Path, item: dict) -> Path:
    vid = video_path(root, item)
    folder = root / folder_name(item)
    vid.parent.mkdir(parents=True, exist_ok=True)
    (folder / MARKER).write_text(json.dumps({"key": f"{item['kind']}:{item['id']}", "title": item["title"],
                                             "made_by": "Placarrd"}))
    if not vid.exists():
        tmp = vid.with_name(vid.name + ".part")
        shutil.copyfile(CLIP, tmp)
        tmp.replace(vid)
    return folder


def _refresh_clip(vid: Path) -> None:
    """Placeholders made with an older stock clip get the current one."""
    try:
        if vid.exists() and vid.stat().st_size != CLIP.stat().st_size:
            tmp = vid.with_name(vid.name + ".part")
            shutil.copyfile(CLIP, tmp)
            tmp.replace(vid)
    except OSError as e:
        log.info("couldn't update clip %s: %s", vid, e)


# ------------------------------------------------------------------ trailers (optional)
def _youtube_id(item: dict, cfg: dict) -> str | None:
    """Radarr's trailer for movies; otherwise TMDB's videos (needs TMDB set up)."""
    t = item.get("trailer") or {}
    if t.get("youtube"):
        return t["youtube"]
    tmdb = cfg["sources"].get("tmdb") or {}
    if not t.get("tmdb") or not tmdb.get("enabled") or not tmdb.get("api_key"):
        return None
    key = tmdb["api_key"]
    s = _session({"Authorization": f"Bearer {key}"} if len(key) > 40 else {})
    base = (tmdb.get("base_url") or "https://api.themoviedb.org").rstrip("/")
    params = {} if len(key) > 40 else {"api_key": key}
    kind = "movie" if t.get("tmdb_kind") == "movie" else "tv"
    vids = _get(s, f"{base}/3/{kind}/{t['tmdb']}/videos", **params).get("results") or []
    vids = [v for v in vids if v.get("site") == "YouTube" and v.get("key")]
    vids.sort(key=lambda v: (v.get("type") != "Trailer", not v.get("official")))
    return vids[0]["key"] if vids else None


def ytdlp_version() -> str | None:
    try:
        from yt_dlp.version import __version__
        return __version__
    except ImportError:
        return None


def trailer_quality(c: dict) -> str:
    """The preferred trailer size from the placeholder settings (anything unknown means the default)."""
    q = str((c or {}).get("trailer_quality") or "").lower()
    return q if q in TRAILER_QUALITIES else TRAILER_DEFAULT


def find_ffmpeg() -> str | None:
    """YouTube only serves 360p as one file; anything bigger comes as separate video and audio
    that ffmpeg joins. The image ships a static ffmpeg (imageio-ffmpeg) for that."""
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def trailer_format(quality: str, ffmpeg: str | None) -> dict:
    """yt-dlp options for a quality. The size is a preference, not a filter: the largest one up to it
    is taken, or the smallest above it when a trailer has nothing that small. H.264 video and AAC
    audio in MP4 are preferred at the same size, since they're the most widely playable."""
    res = ["res"] if quality == "best" else [f"res:{quality[:-1]}"]
    if quality == "360p" or not ffmpeg:
        # one file with video and sound (format 18 is YouTube's 360p MP4), so nothing to join
        return {"format": ("18/" if quality == "360p" else "") + "b[ext=mp4][vcodec!=none][acodec!=none]/b",
                "format_sort": res + ["vcodec:h264", "acodec:aac"]}
    return {"format": "bv*+ba/b", "format_sort": res + ["vcodec:h264", "acodec:aac", "ext:mp4:m4a"],
            "merge_output_format": "mp4", "ffmpeg_location": ffmpeg}


def fetch_trailer(video_id: str, dest: Path, quality: str = TRAILER_DEFAULT) -> tuple[str | None, int | None]:
    """Swap the placeholder's video for the real trailer. Returns (why not, height): why is None on
    success; any failure keeps the video that was there. YouTube needs yt-dlp's EJS scripts and the
    deno runtime (both in the image) to hand out its formats."""
    try:
        import yt_dlp
    except ImportError:
        return "yt-dlp isn't installed", None
    tmp = dest.with_name(dest.stem + ".trailer")
    opts = {**trailer_format(quality, find_ffmpeg()),
            "outtmpl": str(tmp) + ".%(ext)s", "quiet": True, "no_warnings": True, "noplaylist": True,
            "socket_timeout": 30, "retries": 2}
    leftovers = lambda: list(dest.parent.glob(tmp.name + ".*"))
    try:
        with yt_dlp.YoutubeDL(opts) as y:
            info = y.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=True) or {}
        files = [f for f in leftovers() if not f.name.endswith(".part")]
        got = next((f for f in files if f.name == tmp.name + ".mp4"), None) or max(files, key=lambda f: f.stat().st_size, default=None)
        if not got or got.stat().st_size < 50_000:
            raise RuntimeError("nothing usable downloaded")
        got.replace(dest)
        for f in leftovers():
            f.unlink(missing_ok=True)
        h = info.get("height")
        return None, h if isinstance(h, int) else None
    except Exception as e:
        log.info("trailer %s: %s", video_id, e)
        for f in leftovers():
            f.unlink(missing_ok=True)
        msg = re.sub(r"\x1b\[[0-9;]*m", "", str(e)).replace("ERROR: ", "").strip()
        return (msg.splitlines() or ["unknown error"])[0][:200], None


def _trailer_due(tr: dict, now: float, quality: str = TRAILER_DEFAULT) -> bool:
    """Not done yet, or done at another size (trailers from before the setting were 360p). Either way:
    never tried, tried over a day ago, tried with an older yt-dlp, or the size changed since."""
    if tr.get("state") == "done" and tr.get("quality", "360p") == quality:
        return False
    if tr.get("want") != quality:
        return True
    return (now - tr.get("tried", 0) > TRAILER_RETRY_DAYS * 86400) or tr.get("ytdlp") != ytdlp_version()


# ------------------------------------------------------------------ the sync
def sync(cfg: dict, dry: bool = False, say=log.info) -> dict:
    """Make the placeholder folders match what's due. Returns counts."""
    c = cfg["sources"].get("placeholders") or {}
    st = load_state()
    if not c.get("enabled") and not st:
        return {}
    roots = _roots(c)
    wanted, known, errors = gather_wanted(cfg)
    for src, e in errors.items():
        say(f"Placeholders: {src} unavailable ({e}), keeping the ones already made")
    counts = {"created": 0, "removed": 0, "kept": 0, "trailers": 0}

    # remove what's no longer due (the real file arrived, unmonitored, switched off...)
    for key, ent in list(st.items()):
        if key in wanted or ent.get("kind") not in known:
            continue
        if dry:
            say(f"would remove placeholder: {ent.get('title')}")
        elif remove_folder(Path(ent["path"]), roots):
            say(f"removed placeholder: {ent.get('title')}")
            st.pop(key)
        else:
            continue
        counts["removed"] += 1

    # create the new ones; refresh release dates on the rest
    missing_roots = set()
    trailers_left = TRAILERS_PER_RUN if c.get("trailers") else 0
    quality = trailer_quality(c)
    for key, item in wanted.items():
        root = roots[item["kind"]]
        prev = st.get(key)
        ok = prev and (Path(prev["path"]) / MARKER).is_file()
        if ok:
            counts["kept"] += 1
            if not dry and (prev.get("trailer_state") or {}).get("state") != "done":
                _refresh_clip(video_path(root, item))
        elif dry:
            say(f"would add placeholder: {item['title']}")
            counts["created"] += 1
            continue
        elif not root.is_dir():
            missing_roots.add(str(root))
            continue
        else:
            try:
                folder = write_placeholder(root, item)
            except OSError as e:
                say(f"couldn't write placeholder for {item['title']}: {e}")
                continue
            prev = {"path": str(folder), "created": datetime.now(timezone.utc).isoformat()}
            say(f"added placeholder: {item['title']}")
            counts["created"] += 1
        if dry:
            continue
        ent = {**prev, "kind": item["kind"], "title": item["title"], "year": item.get("year"), "ids": item["ids"],
               "release": item["release"], "release_type": item["release_type"], "reason": item.get("reason")}
        st[key] = ent
        # optional: replace the stock clip with the real trailer, a few per run
        tr = ent.get("trailer_state") or {}
        if trailers_left and _trailer_due(tr, time.time(), quality):
            trailers_left -= 1
            vid = video_path(root, item)
            upgrade = tr.get("state") == "done"   # a trailer at another size is already there
            try:
                yt = _youtube_id(item, cfg)
                why = None if yt else ("no trailer on Radarr or TMDB" if item["kind"] == "movie"
                                       else "no trailer on TMDB (shows need TMDB set up)")
            except Exception as e:
                from .engine import short_error
                yt, why = None, f"TMDB: {short_error(e)}"
            if yt and not vid.exists():
                why = "placeholder video missing"
            height = None
            if yt and not why:
                why, height = fetch_trailer(yt, vid, quality)
            tried = {"tried": time.time(), "ytdlp": ytdlp_version(), "want": quality, "why": why}
            if not why:
                ent["trailer_state"] = {"state": "done", "quality": quality, "height": height, **tried}
                counts["trailers"] += 1
                say(f"downloaded trailer: {item['title']}" + (f" ({height}p)" if height else ""))
            elif upgrade:   # keep the trailer it has; try the new size again tomorrow
                ent["trailer_state"] = {**tr, **tried}
                say(f"kept the {tr.get('quality', '360p')} trailer for {item['title']}: {why}")
            else:
                ent["trailer_state"] = {"state": "failed", **tried}
                say(f"no trailer for {item['title']}: {why}")
    for r in sorted(missing_roots):
        say(f"Placeholders: folder {r} doesn't exist. Mount it into the container (see Settings → Coming soon placeholders)")
    if not dry:
        save_state(st)
    if any(counts.values()):
        say("Placeholders: " + ", ".join(f"{v} {k}" for k, v in counts.items() if v))
    return counts


def remove_one(cfg: dict, key: str, say=log.info) -> bool:
    """The real file arrived (a webhook told us): take that title's placeholder down now."""
    roots = _roots(cfg["sources"].get("placeholders") or {})
    with store._lock:
        st = load_state()
        ent = st.get(key)
        if not ent or not remove_folder(Path(ent["path"]), roots):
            return False
        st.pop(key)
        save_state(st)
    say(f"removed placeholder: {ent.get('title')}")
    return True


def remove_all(cfg: dict) -> int:
    roots = _roots(cfg["sources"].get("placeholders") or {})
    st = load_state()
    n = 0
    for key, ent in list(st.items()):
        if remove_folder(Path(ent["path"]), roots):
            st.pop(key)
            n += 1
    save_state(st)
    return n


# ------------------------------------------------------------------ keep them unwatched
PLAYS = "placeholder_plays.json"


def clear_plays(silo, rows: list[dict], say=log.info) -> int:
    """Anyone who played a placeholder gets its watched mark and resume point cleared,
    so it never sits in Continue Watching or shows as watched. Returns profiles cleared.
    Plays are normally cleared the moment they end (see live.py); this catches any it missed."""
    rows = [r for r in rows if (r.get("fields") or {}).get("placeholder.active")]
    remember_items(rows)
    seen = store._read(PLAYS, {})
    seen = {k: v for k, v in (seen if isinstance(seen, dict) else {}).items() if k in {r["content_id"] for r in rows}}
    if not rows:
        store._write(PLAYS, seen)
        return 0
    own = silo.own_profiles()
    tokens, cleared = {}, 0
    try:
        for r in rows:
            cid = r["content_id"]
            plays = silo.plays(cid, series=r.get("kind") == "series", ended_after=seen.get(cid))
            who = {(str(p.get("user_id")), str(p.get("profile_id"))) for p in plays if p.get("profile_id")}
            for user, profile in sorted(who):
                try:
                    unwatch_for(silo, cid, user, profile, own, tokens)
                    cleared += 1
                except Exception as e:
                    from .engine import short_error
                    say(f"couldn't clear the placeholder play of {r.get('title')} for a profile: {short_error(e)}")
                    break  # try again next run (seen isn't moved on)
            else:
                ends = [p.get("ended_at") for p in plays if p.get("ended_at")]
                if ends:
                    seen[cid] = max(ends)
    finally:
        for t in tokens.values():
            silo.end_impersonation(t)
        store._write(PLAYS, seen)
    if cleared:
        say(f"Placeholders: cleared {cleared} watched mark{'s' if cleared != 1 else ''} / resume point{'s' if cleared != 1 else ''}")
    return cleared


def unwatch_for(silo, cid: str, user: str, profile: str, own: set, tokens: dict) -> None:
    """Clear one profile's watched mark and resume point. Profiles on another account are
    reached through an impersonation token, kept in `tokens` for the caller to end."""
    if profile in own:
        silo.unwatch(cid, profile)
        return
    if user not in tokens:
        tokens[user] = silo.impersonate(user)
    silo.unwatch(cid, profile, tokens[user])


ITEMS = "placeholder_items.json"


def remember_items(rows: list[dict]) -> None:
    """The Silo items that are placeholders, as of the last run, for the live listener."""
    store._write(ITEMS, {r["content_id"]: r.get("kind") or "movie" for r in rows if r.get("content_id")})


def silo_items() -> dict[str, str]:
    """content_id -> kind for every placeholder Silo may list: those the last run matched, plus the
    ids Silo derives from the provider tags in the folder names, so a placeholder Silo scanned
    after the last run is known too."""
    known = store._read(ITEMS, {})
    out = dict(known) if isinstance(known, dict) else {}
    for ent in load_state().values():
        kind = "series" if ent.get("kind") == "series" else "movie"
        for k, v in (ent.get("ids") or {}).items():
            if v:
                out.setdefault(f"{kind}-{k.replace('_id', '')}-{str(v).lower()}", kind)
    return out


# ------------------------------------------------------------------ as a data source
def fetch(c: dict, clock: Clock) -> Index:
    """Overlay fields for the titles that are placeholders right now."""
    idx = Index()
    if not c.get("enabled"):
        return idx
    for ent in load_state().values():
        f = {"placeholder.active": True}
        if ent.get("reason"):
            f["placeholder.reason"] = ent["reason"]
        t = _ts(ent.get("release"))
        if t:
            d = clock.days(t)
            if d >= 0:
                f["placeholder.release_in"] = d
                f["placeholder.release_label"] = LABELS.get(ent.get("release_type"), "Out")
        idx.add(ent.get("ids") or {}, f, ent.get("kind"))
    return idx


def test(cfg: dict) -> dict:
    c = cfg["sources"].get("placeholders") or {}
    from .engine import short_error
    if not _arr(cfg, "radarr") and not _arr(cfg, "sonarr"):
        return {"ok": False, "detail": "Needs Radarr or Sonarr set up first"}
    roots = _roots(c)
    for kind, on, name in (("movie", c.get("movies", True), "Movies placeholder"), ("series", c.get("shows", True), "Shows placeholder")):
        if not on:
            continue
        r = roots[kind]
        if not r.is_dir():
            return {"ok": False, "detail": f"{name} folder {r} doesn't exist in the container. Add it as a volume"}
        probe = r / ".placarrd-write-test"
        try:
            probe.write_text("ok")
            probe.unlink()
        except OSError:
            return {"ok": False, "detail": f"Can't write to {r}. Check the volume isn't read-only"}
    try:
        wanted, _, errors = gather_wanted({**cfg, "sources": {**cfg["sources"], "placeholders": {**c, "enabled": True}}})
    except Exception as e:
        return {"ok": False, "detail": short_error(e)}
    if errors:
        return {"ok": False, "detail": "; ".join(f"{k}: {v}" for k, v in errors.items())}
    m = sum(1 for w in wanted.values() if w["kind"] == "movie")
    s = len(wanted) - m
    return {"ok": True, "detail": f"Ready · {m} movie{'s' if m != 1 else ''} and {s} show{'s' if s != 1 else ''} are due"}
