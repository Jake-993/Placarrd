"""The run: gather data, pick overlays for every title, render and upload."""
from __future__ import annotations

import hashlib
import io
import json
import logging
import threading
import time
from datetime import datetime, timezone

from PIL import Image

from . import collections, labels, languages, placeholders, quality, store
from .clients import ApiError, Silo  # noqa: F401 (ApiError: for callers and tests)
from .render import fill_template, has_marker, render_to_jpeg
from .sources import Clock, gather
from .templating import choose

log = logging.getLogger("placarrd")

RUN = {"running": False, "dry": False, "started": None, "finished": None, "scope": None,
       "log": [], "results": [], "summary": {}, "sources": {}, "progress": [0, 0]}

KIND_NAMES = {"movie": "Movies", "series": "Shows"}


def scope_name(kind: str | None, overlay: dict | None) -> str | None:
    """What a partial run covers, for the log and the Activity page (None: everything)."""
    if overlay:
        return f"“{overlay.get('name') or 'Untitled'}” overlay"
    if kind:
        return f"{KIND_NAMES[kind]} overlays"
    return None


def pace(run: dict, now: float | None = None) -> tuple[int | None, int | None]:
    """(percent done, rough seconds left) of a run's posters, from how fast it has gone so far."""
    done, total = (run.get("progress") or [0, 0])[:2]
    if not total:
        return None, None
    pct = int(done * 100 / total)
    since = run.get("progress_since") or run.get("started")
    spent = (now or time.time()) - since if since else 0
    if not run.get("running") or done >= total or done < 3 or spent < 5:
        return pct, None
    return pct, round(spent / done * (total - done))


def in_scope(row: dict, prev: dict | None, kind: str | None, overlay: dict | None) -> bool:
    """Does a partial run touch this title? An overlay run takes the titles that get the overlay
    now and the ones whose poster still carries it from before (so it comes off where it no
    longer matches). The poster is still drawn with every overlay the title gets."""
    if kind and row["kind"] != kind:
        return False
    if overlay:
        return overlay["id"] in row["overlays"] or bool(prev and overlay.get("name") in (prev.get("overlays") or []))
    return True
_run_lock = threading.Lock()
CANCEL = threading.Event()  # set by the Cancel button: a run or restore stops before its next title


def cancel() -> bool:
    """Ask the current run or restore to stop. Titles already being worked on finish; the rest are
    left for the next run. False when nothing can be stopped."""
    if not RUN["running"] or RUN.get("scope") == "collections":
        return False
    CANCEL.set()
    _say("Cancelling: titles already being worked on finish, the rest are left for the next run")
    return True


_log_lock = threading.Lock()


def _say(msg: str) -> None:
    with _log_lock:
        RUN["log"].append(f"{datetime.now().strftime('%H:%M:%S')}  {msg}")
        if len(RUN["log"]) > 600:
            del RUN["log"][:100]
    log.info(msg)


def silo_client(cfg: dict) -> Silo:
    s = cfg["silo"]
    return Silo(s["url"], s["api_key"], s.get("auth_header", "Authorization"), s.get("auth_prefix", "Bearer "))


def _ids(item: dict) -> dict:
    out = {}
    for key in ("tmdb_id", "tvdb_id", "imdb_id"):
        v = item.get(key) or (item.get("provider_ids") or {}).get(key.replace("_id", ""))
        if v:
            out[key] = str(v)
    return out


def _silo_dates(it: dict, clock) -> dict:
    """Added and release dates from Silo's own item, whatever the field is called."""
    from .sources import _ts
    out = {}
    for key, names in (("added", ("added_at", "date_added", "dateAdded", "created_at", "createdAt")),
                       ("released", ("release_date", "releaseDate", "premiere_date", "premiereDate",
                                     "first_air_date", "originally_available_at", "air_date"))):
        t = next((_ts(it[n]) for n in names if it.get(n)), None)
        if not t:
            continue
        d = clock.days(t)
        if key == "added":
            out["silo.added_ago"] = max(-d, 0)
        elif d > 0:
            out["silo.released_in"] = d
        else:
            out["silo.released_ago"] = -d
    return out


SILO_EXTRAS = {"genres": "silo.genres", "content_rating": "silo.content_rating", "rating_imdb": "silo.rating_imdb",
               "rating_tmdb": "silo.rating_tmdb", "rating_rt_critic": "silo.rating_rt_critic",
               "rating_rt_audience": "silo.rating_rt_audience", "studios": "silo.studios", "networks": "silo.networks",
               "original_language": "silo.language", "show_status": "silo.status"}


def _silo_extras(it: dict) -> dict:
    """Genres, ratings, studios and networks straight from Silo's catalog."""
    out = {}
    for src, key in SILO_EXTRAS.items():
        v = it.get(src)
        if isinstance(v, list):
            v = [x.get("name") if isinstance(x, dict) else x for x in v]
            v = [str(x) for x in v if x]
        if v not in (None, "", []):
            out[key] = v
    return out


def layers_for(chosen: list[dict]) -> list[dict]:
    """Overlays higher in the list draw on top."""
    out = []
    for ov in reversed(chosen):
        out.extend(ov["layers"])
    return out


def _fingerprint(layers: list, fields: dict) -> str:
    texts = [fill_template(l.get("text", ""), fields) for l in layers if l.get("type") == "text"]
    blob = json.dumps({"l": layers, "t": texts}, sort_keys=True, default=str)
    return hashlib.sha1(blob.encode()).hexdigest()[:16]


def build_row(kind: str, it: dict, indexes: dict, clock, cfg: dict) -> dict:
    """One Silo title: its fields from every source and the overlays it gets."""
    ids = _ids(it)
    fields = {"silo.title": it.get("title"), "silo.year": it.get("year"), "silo.type": kind, **_silo_dates(it, clock),
              **_silo_extras(it)}
    fields.update(quality.series_fields(it["content_id"]) if kind == "series" else quality.title_fields(it.get("versions")))
    matched = []
    for src, idx in indexes.items():
        got = idx.get(ids, kind)
        if got:
            matched.append(src)
            fields.update(got)
    # fall back to Sonarr/Radarr dates when Silo doesn't expose its own
    if "silo.released_ago" not in fields and "silo.released_in" not in fields:
        alt = fields.get("radarr.release_ago", fields.get("radarr.cinema_ago", fields.get("sonarr.first_aired_ago")))
        if alt is not None:
            fields["silo.released_ago"] = alt
    if "silo.language" not in fields:  # Silo didn't say: Radarr's or Sonarr's name for it, as a code
        lang = languages.code(fields.get("radarr.language") or fields.get("sonarr.language"))
        if lang:
            fields["silo.language"] = lang
    if "silo.added_ago" not in fields:
        alt = fields.get("radarr.added_ago", fields.get("sonarr.added_ago"))
        if alt is not None:
            fields["silo.added_ago"] = alt
    got = labels.fields(str(it["content_id"]), kind, ids)
    if got:
        matched.append("api")
        fields.update(got)
    if fields.get("placeholder.active"):
        fields.pop("silo.added_ago", None)  # a placeholder isn't really new on Silo
    chosen = choose(cfg["overlays"], fields, kind, clock.today)
    return {"content_id": it["content_id"], "kind": kind, "title": it.get("title"), "year": it.get("year"), "ids": ids,
            "poster_url": it.get("poster_url"), "fields": fields, "sources": matched,
            "library_ids": [str(x) for x in it.get("library_ids") or []],
            "overlays": [o["id"] for o in chosen]}


def relabel(rows: list[dict], cfg: dict) -> list[dict]:
    """Bring cached rows up to date with labels set since they were read (no network needed)."""
    stamp = labels.stamp()
    today = Clock(cfg["timezone"]).today
    for row in rows:
        if row.get("_labels") == stamp:
            continue
        f = {k: v for k, v in row["fields"].items() if not k.startswith("api.")}
        f.update(labels.fields(str(row["content_id"]), row["kind"], row.get("ids") or {}))
        row["fields"] = f
        row["sources"] = [s for s in row["sources"] if s != "api"] + (["api"] if "api.labels" in f else [])
        row["overlays"] = [o["id"] for o in choose(cfg["overlays"], f, row["kind"], today)]
        row["_labels"] = stamp
    return rows


# What the last full plan saw, so a webhook can refresh one title without re-reading everything.
LAST = {"indexes": None, "full": False}  # full: every source, not just the non-*arr ones a webhook reads
SILO_IDS = "silo_ids.json"


def id_keys(kind: str, ids: dict) -> list[str]:
    return [f"{kind}:{k}:{v}" for k, v in sorted(ids.items()) if v]


def fetch_inputs(cfg: dict) -> tuple[list, dict, dict]:
    """Everything a plan reads from outside: Silo's catalog and every source's data.
    Silo's shows, Silo's movies and each source are fetched side by side, so a big
    library waits for the slowest of them rather than all of them in a row."""
    from concurrent.futures import ThreadPoolExecutor
    lib = cfg["silo"].get("library_id") or None
    kinds = [k for k in ("series", "movie") if cfg["silo"].get("movies" if k == "movie" else "series", True)]
    episodes = "series" in kinds and quality.needs_episodes(cfg)
    with ThreadPoolExecutor(max_workers=len(kinds) + 2) as ex:
        # one Silo client each: a requests session isn't safe to share between threads
        silo_jobs = [(k, ex.submit(silo_client(cfg).list_items, k, lib)) for k in kinds]
        ep_job = ex.submit(silo_client(cfg).list_items, "episode", lib) if episodes else None
        src_job = ex.submit(gather, cfg["sources"], cfg["timezone"])
        items = [(k, it) for k, job in silo_jobs for it in job.result()]
        indexes, errors = src_job.result()
        if ep_job:
            try:
                quality.save_series(quality.by_series(ep_job.result()))
            except Exception as e:  # shows keep the quality the last run saw
                errors["silo"] = "Couldn’t read episodes for show quality: " + short_error(e)
    items = [(k, it) for k, it in items if isinstance(it, dict) and it.get("content_id")]  # skip malformed rows
    LAST.update(indexes=indexes, full=True)
    where = {}
    for kind, it in items:
        for key in id_keys(kind, _ids(it)):
            where.setdefault(key, []).append(str(it["content_id"]))
    try:
        store._write(SILO_IDS, where)
    except OSError:
        pass
    return items, indexes, errors


def build_rows(cfg: dict, items: list, indexes: dict) -> list[dict]:
    """The overlays every title gets today, from already-fetched data (no network)."""
    clock = Clock(cfg["timezone"])
    return [build_row(kind, it, indexes, clock, cfg) for kind, it in items]


def plan(cfg: dict) -> tuple[list[dict], dict]:
    items, indexes, errors = fetch_inputs(cfg)
    return build_rows(cfg, items, indexes), errors


WORKERS = 4  # posters processed at once; Silo uploads dominate the time
GIVE_UP_AFTER = 20  # consecutive failures before a run stops (the next run tries again)


def short_error(e: Exception) -> str:
    import requests
    if isinstance(e, requests.exceptions.ConnectionError):
        return "can't reach the server"
    if isinstance(e, requests.exceptions.Timeout):
        return "the server took too long to answer"
    code = getattr(getattr(e, "response", None), "status_code", None)
    if code in (401, 403):
        return f"the API key was refused (HTTP {code})"
    if code == 404:
        return "nothing found at that address (HTTP 404). Check the address and port"
    msg = str(e)
    return msg if len(msg) < 400 else msg[:397] + "…"


MIN_POSTER_WIDTH = 500  # Silo's card-size copy is 300 px; real posters are 1000 px or more


def _width(data: bytes) -> int:
    try:
        return Image.open(io.BytesIO(data)).size[0]
    except Exception:
        return 0


def _too_small(data: bytes) -> bool:
    return _width(data) < MIN_POSTER_WIDTH


def _full_poster(silo, cid: str, row: dict) -> bytes:
    """The clean poster at full size. Silo's catalog list only links the 300 px card copy."""
    if hasattr(silo, "original_poster"):
        return silo.original_poster(cid)
    return silo.download_poster(cid, row["poster_url"]) if hasattr(silo, "download_poster") else silo.download(row["poster_url"])


def _clean(data: bytes | None) -> bool:
    return bool(data) and not has_marker(data) and not _too_small(data)


# Whether Silo's own "apply image" step works this run: None until the first try, which runs on its
# own (the other workers wait for it), so a broken step is tried once per run and reported once.
_apply = {"ok": None}
_apply_lock = threading.Lock()


def _reset_apply() -> None:
    _apply["ok"] = None


def _apply_via_silo(silo, cid: str, image: dict) -> bytes | None:
    """Ask Silo to apply a provider poster, then read it back at full size. None when Silo's apply
    step is known not to work this run (or fails now with a server error)."""
    def attempt():
        silo.apply_image(cid, image)
        return silo.original_poster(cid)
    if _apply["ok"] is False:
        return None
    if _apply["ok"] is None:
        with _apply_lock:
            if _apply["ok"] is None:
                try:
                    data = attempt()
                except Exception as e:
                    if getattr(e, "status", None) and e.status >= 500:
                        _apply["ok"] = False
                        _say(f"Silo couldn't apply a provider poster ({short_error(e)}), so for the rest of this run "
                             "Placarrd downloads them from the provider and uploads them itself")
                        return None
                    raise
                _apply["ok"] = True
                return data
        if _apply["ok"] is False:
            return None
    try:
        return attempt()
    except Exception as e:
        if getattr(e, "status", None) and e.status >= 500:
            return None
        raise


def _sized_for_upload(data: bytes) -> bytes:
    """Silo takes images up to 10 MiB: re-encode a bigger provider original as a JPEG."""
    if len(data) <= 9_500_000:
        return data
    buf = io.BytesIO()
    Image.open(io.BytesIO(data)).convert("RGB").save(buf, "JPEG", quality=92)
    return buf.getvalue()


def _recover(silo, cid: str, title: str, dry: bool) -> bytes | None:
    """Silo has no clean full-size poster for this title (it shows our overlay, or a thumbnail):
    put a poster from Silo's own metadata providers back, as picking one in Silo would, and return
    it at full size. When Silo can't apply it (its apply step fails for some titles), the image is
    downloaded here and uploaded instead. None when there's no usable poster (or in a dry run,
    which changes nothing). Logs one line per title."""
    if not hasattr(silo, "provider_posters"):
        return None
    try:
        choices = silo.provider_posters(cid)
    except Exception as e:
        _say(f"couldn't list posters for {title}: {short_error(e)}")
        return None
    if not choices:
        _say(f"no full-size poster for {title}: Silo's providers offer none")
        return None
    if dry:
        _say(f"would put a full-size poster from Silo's providers back on {title}")
        return None
    problems = []
    # posters the list says are big enough first, in Silo's order (best first)
    choices = sorted(choices, key=lambda i: 0 < int(i.get("width") or 0) < MIN_POSTER_WIDTH)
    for image in choices[:3]:  # a dead link or tiny image moves on to the next
        try:
            data = _apply_via_silo(silo, cid, image) if hasattr(silo, "apply_image") else None
        except Exception as e:
            data = None
            problems.append(short_error(e))
        if _clean(data):
            _say(f"put a full-size poster from Silo's providers back on {title}")
            return data
        if not hasattr(silo, "fetch_image"):
            continue
        try:
            data = silo.fetch_image(image)
        except Exception as e:
            problems.append(f"downloading it failed: {short_error(e)}")
            continue
        if data is None:
            problems.append("no downloadable link for it")
            continue
        if not _clean(data):
            problems.append(f"the poster downloaded is only {_width(data)} px wide")
            continue
        try:
            silo.upload_poster(cid, _sized_for_upload(data))
        except Exception as e:
            problems.append(f"uploading it failed: {short_error(e)}")
            continue
        _say(f"put a full-size poster from {image.get('provider_id') or 'a provider'} back on {title}")
        return data
    _say(f"no full-size poster for {title}: " + ("; ".join(dict.fromkeys(problems)) or "none of Silo's provider posters is big enough"))
    return None


def _save_backup(orig, data: bytes) -> None:
    tmp = orig.with_suffix(".part")
    tmp.write_bytes(data)
    tmp.replace(orig)  # never leave a half-written backup behind


def _restore(silo, cid: str, title: str, backup: bytes) -> bool:
    """Put the backup back. A thumbnail-sized backup (from an older version) only goes back while
    Silo still shows our overlay: a poster picked since in Silo is better than it."""
    if _too_small(backup) and hasattr(silo, "original_poster"):
        try:
            current = silo.original_poster(cid)
        except Exception:
            current = None
        if current and not has_marker(current):
            _say(f"left {title} as it is on Silo: its poster was changed there, and the backup is only a thumbnail")
            return False
        data = _recover(silo, cid, title, False)  # a full-size provider poster beats the thumbnail
        if data:
            _save_backup(store.original_path(cid), data)
            return True
    silo.upload_poster(cid, backup)
    return True


def _process(row: dict, prev: dict | None, by_id: dict, silo, dry: bool, force: bool) -> tuple[str | None, dict | None]:
    """Work out and carry out one title. Returns (action, new state entry or None to drop it)."""
    cid = row["content_id"]
    chosen = [by_id[i] for i in row["overlays"] if i in by_id]
    if not chosen:
        if not prev:
            return None, None
        orig = store.original_path(cid)
        if not orig.exists():
            _say(f"can't restore {row['title']}: no clean backup — reset its poster in Silo")
        elif not dry:
            _restore(silo, cid, row["title"], orig.read_bytes())
        return "restored", None
    layers = layers_for(chosen)
    fp = _fingerprint(layers, row["fields"])
    orig = store.original_path(cid)
    if prev and prev.get("fingerprint") == fp and not force:
        if prev.get("full"):
            return "unchanged", prev
        # recorded before backups were checked for size: a thumbnail backup gets redone below
        if not (orig.exists() and _too_small(orig.read_bytes())):
            return "unchanged", {**prev, "full": True}
    if orig.exists() and _too_small(orig.read_bytes()):
        # saved from Silo's card-size copy by an older version: back up the full-size poster instead,
        # from Silo when it shows a clean one, else from Silo's metadata providers
        try:
            data = _full_poster(silo, cid, row)
        except Exception as e:
            data = None
            _say(f"couldn't read the full-size poster of {row['title']}: {short_error(e)}")
        if not _clean(data):
            data = _recover(silo, cid, row["title"], dry)
        if data:
            _save_backup(orig, data)
            _say(f"replaced the thumbnail backup of {row['title']} with a full-size poster")
        else:
            _say(f"skip {row['title']}: its backup is only a {_width(orig.read_bytes())} px thumbnail"
                 + (" (a real run puts a provider poster back)" if dry else ""))
            return "skipped", prev
    if not orig.exists():
        if prev:
            _say(f"skip {row['title']}: overlay recorded but no clean backup")
            return "skipped", prev
        if not row.get("poster_url"):
            _say(f"skip {row['title']}: no poster in Silo")
            return "skipped", None
        data = _full_poster(silo, cid, row)
        if not _clean(data):
            why = "already has a Placarrd overlay" if has_marker(data) else f"is only {_width(data)} px wide"
            data = _recover(silo, cid, row["title"], dry)
            if not data:
                _say(f"skip {row['title']}: its poster in Silo {why} and there's no clean full-size one to use instead")
                return "skipped", None
        _save_backup(orig, data)
    jpeg = render_to_jpeg(orig.read_bytes(), layers, row["fields"])
    if dry:
        store.preview_path(cid).write_bytes(jpeg)
        return "applied", prev
    silo.upload_poster(cid, jpeg)
    return "applied", {"overlays": [o["name"] for o in chosen], "fingerprint": fp, "title": row["title"], "full": True,
                       "applied": datetime.now(timezone.utc).isoformat()}


def run(dry: bool = False, force: bool = False, wait: float = 0, kind: str | None = None,
        overlay_id: str | None = None) -> None:
    """wait: seconds to wait for a webhook refresh that's busy (they take seconds).
    kind ("movie" or "series") or overlay_id narrows the run to those titles' posters only;
    placeholders and collections are left for a full run."""
    from concurrent.futures import ThreadPoolExecutor, as_completed
    if not (_run_lock.acquire(timeout=wait) if wait else _run_lock.acquire(blocking=False)):
        return
    try:
        cfg = store.load_config()
        by_id = {o["id"]: o for o in cfg["overlays"]}
        overlay = by_id.get(overlay_id) if overlay_id else None
        scope = scope_name(kind, overlay)
        partial = bool(kind or overlay_id)
        _reset_apply()
        CANCEL.clear()
        RUN.update(running=True, dry=dry, started=time.time(), finished=None, log=[], results=[], summary={},
                   progress=[0, 0], progress_since=None, scope=scope)
        if overlay_id and not overlay:
            _say("Run stopped: that overlay no longer exists")
            return
        silo = silo_client(cfg)
        _say(("Dry run" if dry else "Run") + (f" of {scope}" if scope else "") + " started")
        if not partial:
            try:
                placeholders.sync(cfg, dry, _say)
            except Exception as e:
                _say(f"Placeholders skipped: {short_error(e)}")
        rows, errors = plan(cfg)
        RUN["sources"] = errors
        for k, e in errors.items():
            _say(f"{k} unavailable: {e}")
        _say(f"{len(rows)} titles in Silo · {sum(1 for r in rows if r['overlays'])} with an overlay")
        if not partial and not dry and cfg["sources"].get("placeholders", {}).get("enabled"):
            try:
                placeholders.clear_plays(silo, rows, _say)
            except Exception as e:
                _say(f"Couldn't clear placeholder plays: {short_error(e)}")
        state = store.load_state()
        counts = {"applied": 0, "restored": 0, "unchanged": 0, "skipped": 0, "failed": 0}
        RUN["summary"] = counts  # live: the Activity page polls this during the run
        work = [r for r in rows if (r["overlays"] or r["content_id"] in state)
                and in_scope(r, state.get(r["content_id"]), kind, overlay)]
        if partial:
            _say(f"{len(work)} of them in this run")
        RUN["progress"] = [0, len(work)]
        RUN["progress_since"] = time.time()  # posters start here: the time left is worked out from this
        lock = threading.Lock()
        done_since_save = 0
        streak = 0
        stop = threading.Event()

        def finish(row, action, entry):
            nonlocal done_since_save, streak
            with lock:
                cid = row["content_id"]
                RUN["progress"][0] += 1
                if action is None:
                    return
                streak = streak + 1 if action == "failed" else 0
                if streak >= GIVE_UP_AFTER and not stop.is_set():
                    stop.set()
                    _say(f"Stopping: {GIVE_UP_AFTER} titles failed in a row. Nothing else will be touched; the next run carries on.")
                counts[action] += 1
                if not dry and action != "failed":
                    if entry is None:
                        state.pop(cid, None)
                    else:
                        state[cid] = entry
                names = ", ".join(by_id[i]["name"] for i in row["overlays"] if i in by_id)
                RUN["results"].append({"content_id": cid, "title": row["title"], "action": action, "overlays": names})
                RUN["results"] = RUN["results"][-2000:]
                if action in ("applied", "restored"):
                    _say(f"{action:8s} {row['title']} — {names or 'original poster'}")
                done_since_save += 1
                if not dry and done_since_save >= 25:  # survive a restart mid-run
                    store.save_state(state)
                    done_since_save = 0

        def job(row):
            if stop.is_set() or CANCEL.is_set():
                return None, None
            try:
                return _process(row, state.get(row["content_id"]), by_id, silo, dry, force)
            except Exception as e:
                _say(f"failed {row['title']}: {short_error(e)}")
                return "failed", None

        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            futures = {pool.submit(job, r): r for r in work}
            for fut in as_completed(futures):
                action, entry = fut.result()
                finish(futures[fut], action, entry)
        if not dry:
            store.save_state(state)
        if not partial and not CANCEL.is_set():
            _collections(cfg, silo, rows, dry)
        RUN["summary"] = counts
        if stop.is_set() or CANCEL.is_set():
            counts["not tried"] = len(work) - sum(counts.values())
        if CANCEL.is_set():
            _say("Cancelled" + ("" if partial else ": collections are left for the next run"))
        _say("Finished: " + (", ".join(f"{v} {k}" for k, v in counts.items() if v) or "nothing to do"))
    except Exception as e:
        _say(f"Run stopped: {short_error(e)}")
    finally:
        RUN.update(running=False, finished=time.time())
        _run_lock.release()


def _collections(cfg: dict, silo, rows: list[dict], dry: bool) -> None:
    try:
        RUN["collections"] = collections.sync(cfg, silo, rows, dry, _say)
    except Exception as e:
        _say(f"Collections stopped: {short_error(e)}")
        return
    # placeholders for the titles list collections are missing: made now, so Silo can scan them in
    if any(collections.normalise(c)["missing"]["placeholders"] for c in cfg.get("collections") or [] if isinstance(c, dict)):
        try:
            placeholders.sync(cfg, dry, _say)
        except Exception as e:
            _say(f"Placeholders skipped: {short_error(e)}")


def run_collections(dry: bool = False) -> None:
    """Only the collections, for the Collections page's Sync now button."""
    if not _run_lock.acquire(blocking=False):
        return
    try:
        RUN.update(running=True, dry=dry, started=time.time(), finished=None, log=[], results=[], summary={}, progress=[0, 0],
                   progress_since=None, scope="collections")
        cfg = store.load_config()
        _say(("Collections dry run" if dry else "Collections sync") + " started")
        rows, errors = plan(cfg)
        RUN["sources"] = errors
        for k, e in errors.items():
            _say(f"{k} unavailable: {e}")
        _collections(cfg, silo_client(cfg), rows, dry)
    except Exception as e:
        _say(f"Collections stopped: {short_error(e)}")
    finally:
        RUN.update(running=False, finished=time.time())
        _run_lock.release()


def restore_all() -> None:
    if not _run_lock.acquire(timeout=120):
        return
    try:
        counts = {"applied": 0, "restored": 0, "unchanged": 0, "skipped": 0, "failed": 0}
        RUN.update(running=True, dry=False, started=time.time(), finished=None, log=[], results=[],
                   summary=counts, scope="restore", progress=[0, 0], progress_since=None)  # live counts
        silo = silo_client(store.load_config())
        _reset_apply()
        CANCEL.clear()
        state = store.load_state()
        RUN.update(progress=[0, len(state)], progress_since=time.time())
        _say(f"Restoring {len(state)} posters")
        for n, cid in enumerate(list(state), 1):
            if CANCEL.is_set():
                _say(f"Cancelled: {len(state)} posters still have their overlay")
                break
            orig = store.original_path(cid)
            title = state[cid].get("title", cid)
            try:
                if orig.exists() and _restore(silo, cid, title, orig.read_bytes()):
                    _say(f"restored {title}")
                    counts["restored"] += 1
                else:
                    counts["skipped"] += 1
                state.pop(cid)
            except Exception as e:
                _say(f"failed {title}: {short_error(e)}")
                counts["failed"] += 1
            RUN["progress"][0] += 1
            if not n % 25:
                store.save_state(state)  # survive a restart mid-way
        store.save_state(state)
        _say("Restore finished: " + (", ".join(f"{v} {k}" for k, v in counts.items() if v) or "nothing to do"))
    finally:
        RUN.update(running=False, finished=time.time())
        _run_lock.release()


def due(now_local: datetime, now_ts: float, sch: dict, last_daily, last_any: float) -> str | None:
    """Which scheduled run (if any) should start now."""
    if not sch.get("enabled") or not sch.get("armed"):
        return None  # scheduled runs only start after you've applied once yourself
    t = str(sch.get("time") or "").strip()
    try:
        hh, mm = (int(x) for x in t.split(":")[:2])
    except ValueError:
        hh = mm = None
    if hh is not None and last_daily != now_local.date() and (now_local.hour, now_local.minute) >= (hh, mm) \
            and (now_local.hour * 60 + now_local.minute) - (hh * 60 + mm) < 5:
        return "daily"   # within 5 minutes of the set time, once a day
    every = float(sch.get("every_hours") or 0)
    if every > 0 and now_ts - last_any >= every * 3600:
        return "interval"
    return None


def scheduler() -> None:
    """Daily run at the set time, plus an optional re-check every N hours.
    Re-checks only upload posters whose text or design actually changed."""
    from .sources import safe_zone
    last_daily, last_any = None, time.time()
    while True:
        try:
            cfg = store.load_config()
            now = datetime.now(safe_zone(cfg.get("timezone")))
            which = due(now, time.time(), cfg.get("schedule", {}), last_daily, last_any)
            if which:
                if which == "daily":
                    last_daily = now.date()
                last_any = time.time()
                log.info("scheduled %s run", which)
                run(wait=300)
        except Exception as e:
            log.warning("scheduler: %s", e)
        time.sleep(20)
