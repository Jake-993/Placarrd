"""Sonarr and Radarr webhooks: refresh one title's overlays as soon as something changes.

Sonarr/Radarr → Settings → Connect → Webhook, pointed at
    http://<placarrd>:7272/api/webhook/sonarr?token=…   (or /radarr)

Only the title in the event is touched: its Sonarr/Radarr data is fetched on its own,
the other sources come from the last full run, and only its Silo item(s) are re-rendered.
An import also takes down that title's coming-soon placeholder straight away.

Silo has to scan a new file before the title is in its catalog, so a title that isn't
there yet is tried again a few times (see LADDER). The scheduled runs carry on as before.
"""
from __future__ import annotations

import hmac
import logging
import secrets
import threading
import time
from collections import deque

from . import engine, placeholders, store
from .sources import FETCHERS, Clock, fetch_radarr, fetch_sonarr

log = logging.getLogger("placarrd")

IMPORTS = {"Download", "ImportComplete"}  # a file arrived (new or upgrade)
DELETES = {"MovieDelete", "SeriesDelete"}  # the title itself is gone from Radarr/Sonarr
REFRESH = IMPORTS | DELETES | {"Rename", "MovieFileDelete", "EpisodeFileDelete"}
LADDER = [20, 120, 600, 1800]  # seconds after the event: first try, then retries while Silo catches up
BUSY_RETRY = 30

_jobs: dict[str, dict] = {}
_cond = threading.Condition()
EVENTS: deque = deque(maxlen=30)  # the latest few, shown in Settings


# ------------------------------------------------------------------ token
def ensure_token() -> str:
    """A random token for the webhook address, made once and kept in config.json."""
    with store._lock:
        cfg = store.load_config()
        tok = (cfg.get("webhooks") or {}).get("token")
        if tok:
            return tok
        saved = store._read("config.json", {})
        saved = saved if isinstance(saved, dict) else {}
        tok = secrets.token_urlsafe(18)
        saved.setdefault("webhooks", {})["token"] = tok
        store._write("config.json", saved)
        return tok


def new_token() -> str:
    with store._lock:
        saved = store._read("config.json", {})
        saved = saved if isinstance(saved, dict) else {}
        tok = secrets.token_urlsafe(18)
        saved.setdefault("webhooks", {})["token"] = tok
        store._write("config.json", saved)
        return tok


def token_ok(given: str) -> bool:
    return bool(given) and hmac.compare_digest(str(given), ensure_token())


# ------------------------------------------------------------------ events in
def parse(app: str, body: dict) -> dict | None:
    """The title an event is about, or None if there isn't one."""
    if app == "radarr":
        m = body.get("movie") or {}
        kind, ids = "movie", {"tmdb_id": m.get("tmdbId"), "imdb_id": m.get("imdbId")}
        ph_key = f"movie:{m['tmdbId']}" if m.get("tmdbId") else None
    else:
        m = body.get("series") or {}
        kind, ids = "series", {"tvdb_id": m.get("tvdbId"), "tmdb_id": m.get("tmdbId"), "imdb_id": m.get("imdbId")}
        ph_key = f"series:{m['tvdbId']}" if m.get("tvdbId") else None
    ids = {k: str(v) for k, v in ids.items() if v and str(v) != "0"}
    if not ids:
        return None
    return {"app": app, "kind": kind, "arr_id": m.get("id"), "ids": ids, "ph_key": ph_key,
            "title": m.get("title") or "Unknown title", "year": m.get("year")}


def _record(app: str, event: str, title: str, status: str) -> dict:
    ev = {"at": time.time(), "app": app, "event": event, "title": title, "status": status}
    EVENTS.appendleft(ev)
    return ev


def receive(app: str, body: dict) -> dict:
    event = str(body.get("eventType") or "")
    if event == "Test":
        _record(app, event, "", "Test received. Webhooks from " + app.capitalize() + " are working.")
        return {"ok": True, "action": "test"}
    if event not in REFRESH:
        return {"ok": True, "action": "ignored"}  # grabs, health checks and so on change nothing on a poster
    t = parse(app, body if isinstance(body, dict) else {})
    if not t:
        _record(app, event, "", "Ignored: no TMDB, TVDB or IMDb id in the event")
        return {"ok": True, "action": "ignored"}
    label = t["title"] + (f" ({t['year']})" if t.get("year") else "")
    key = f"{t['kind']}:" + ",".join(f"{k}={v}" for k, v in sorted(t["ids"].items()))
    with _cond:
        job = _jobs.get(key)
        if job:  # a season pack sends one event per episode: they become one refresh
            job["import"] = job["import"] or event in IMPORTS
            job["deleted"] = event in DELETES
            job["attempt"], job["due"] = 0, time.time() + LADDER[0]
            job["ev"]["status"] = "Queued"
            job["ev"]["event"] = event
        else:
            job = {**t, "import": event in IMPORTS, "deleted": event in DELETES, "attempt": 0,
                   "due": time.time() + LADDER[0], "ev": _record(app, event, label, "Queued")}
            _jobs[key] = job
        _cond.notify_all()
    log.info("webhook: %s %s from %s", event, label, app)
    return {"ok": True, "action": "queued"}


def enqueue(kind: str, ids: dict, title: str, why: str, app: str = "api", delay: float = 0) -> dict:
    """Refresh one title soon, the same way a webhook does (used by the public API).
    Retries while Silo catches up, like a webhook import."""
    ids = {k: str(v) for k, v in ids.items() if v and str(v) != "0"}
    key = f"{kind}:" + ",".join(f"{k}={v}" for k, v in sorted(ids.items()))
    with _cond:
        job = _jobs.get(key)
        if job:
            job["attempt"], job["due"] = 0, min(job["due"], time.time() + delay)
            job["ev"]["status"] = "Queued"
        else:
            job = {"app": app, "kind": kind, "arr_id": None, "ids": ids, "ph_key": None, "title": title,
                   "import": False, "deleted": False, "attempt": 0, "due": time.time() + delay,
                   "ev": _record(app, why, title, "Queued")}
            _jobs[key] = job
        _cond.notify_all()
    return job["ev"]


# ------------------------------------------------------------------ one title
def _other_indexes(cfg: dict) -> dict:
    """Every source but Sonarr and Radarr, from the last full run (fetched once if there wasn't one)."""
    cached = engine.LAST.get("indexes")
    if cached is None:
        clock = Clock(cfg["timezone"])
        cached = {}
        for key, fn in FETCHERS.items():
            c = cfg["sources"].get(key) or {}
            if key in ("sonarr", "radarr", "placeholders") or not c.get("enabled"):
                continue
            try:
                cached[key] = fn(c, clock)
            except Exception as e:
                log.warning("webhook: %s unavailable: %s", key, e)
        engine.LAST["indexes"] = cached
    return {k: v for k, v in cached.items() if k not in ("sonarr", "radarr", "placeholders")}


def _all_indexes(cfg: dict) -> dict:
    """Every source, from the last full run (read once now if there wasn't one). An API refresh
    isn't about a Sonarr or Radarr change, so their data from that run is still right."""
    cached = engine.LAST.get("indexes")
    if cached is None or not engine.LAST.get("full"):
        from .sources import gather
        cached, _ = gather(cfg["sources"], cfg["timezone"])
        engine.LAST.update(indexes=cached, full=True)
    return {k: v for k, v in cached.items() if k != "placeholders"}


def _find(silo, cfg: dict, job: dict, search: bool) -> list[dict]:
    """The title's Silo item(s): by the ids the last run saw, else by reading that kind's catalog."""
    keys = set(engine.id_keys(job["kind"], job["ids"]))
    known = store._read(engine.SILO_IDS, {})
    known = known if isinstance(known, dict) else {}
    found = {}
    for cid in {c for k in keys for c in known.get(k, [])}:
        it = silo.get_item(cid)
        if it:
            found[str(it["content_id"])] = it
    if search or not found:
        for it in silo.list_items(job["kind"], cfg["silo"].get("library_id") or None):
            if isinstance(it, dict) and it.get("content_id") and keys & set(engine.id_keys(job["kind"], engine._ids(it))):
                found[str(it["content_id"])] = it
        with store._lock:  # remember them, so the next event for this title skips the search
            known = store._read(engine.SILO_IDS, {})
            known = known if isinstance(known, dict) else {}
            for cid, it in found.items():
                for k in engine.id_keys(job["kind"], engine._ids(it)):
                    if cid not in known.setdefault(k, []):
                        known[k].append(cid)
            store._write(engine.SILO_IDS, known)
    return list(found.values())


def refresh(job: dict) -> str:
    """Re-check one title. Returns done, retry (not on Silo yet) or busy (a full run is going)."""
    if not engine._run_lock.acquire(blocking=False):
        return "busy"
    notes = []
    say = lambda m: (notes.append(m), log.info("webhook: %s", m))
    try:
        cfg = store.load_config()
        if job["app"] in ("sonarr", "radarr") and not (cfg.get("webhooks") or {}).get("enabled", True):
            job["ev"]["status"] = "Skipped: webhooks are switched off"
            return "done"
        if not cfg["silo"].get("url"):
            job["ev"]["status"] = "Skipped: Silo isn't set up"
            return "done"
        if not cfg["schedule"].get("armed"):
            job["ev"]["status"] = "Skipped: press Apply to Silo once first"
            return "done"
        if not cfg["silo"].get("movies" if job["kind"] == "movie" else "series", True):
            job["ev"]["status"] = f"Skipped: {'Movies' if job['kind'] == 'movie' else 'Shows'} are switched off in Settings"
            return "done"
        ph_on = (cfg["sources"].get("placeholders") or {}).get("enabled")
        if job["import"] and job.get("ph_key") and not job.get("ph_checked"):
            job["ph_checked"] = True
            if placeholders.remove_one(cfg, job["ph_key"], lambda m: say("Removed its coming-soon placeholder")):
                job["placeholder"] = True
        clock = Clock(cfg["timezone"])
        indexes = _all_indexes(cfg) if job["app"] == "api" else _other_indexes(cfg)
        arr = cfg["sources"].get(job["app"]) or {}
        if arr.get("enabled") and arr.get("url") and arr.get("api_key") and job.get("arr_id") and not job["deleted"]:
            fetch = fetch_radarr(arr, clock, movie_id=job["arr_id"]) if job["app"] == "radarr" \
                else fetch_sonarr(arr, clock, series_id=job["arr_id"])
            indexes[job["app"]] = fetch
        if ph_on:
            indexes["placeholders"] = placeholders.fetch(cfg["sources"]["placeholders"], clock)
        silo = engine.silo_client(cfg)
        items = _find(silo, cfg, job, search=bool(job.get("placeholder")))
        if not items:
            return "retry"
        by_id = {o["id"]: o for o in cfg["overlays"]}
        state = store.load_state()
        result = "done"
        for it in items:
            row = engine.build_row(job["kind"], it, indexes, clock, cfg)
            cid = row["content_id"]
            action, entry = engine._process(row, state.get(cid), by_id, silo, False, False)
            if action is None:
                continue
            if action == "skipped" and not entry:
                result = "retry"  # usually Silo hasn't fetched its artwork yet
            if entry is None:
                state.pop(cid, None)
            else:
                state[cid] = entry
            if action in ("applied", "restored"):
                say("Poster updated" if action == "applied" else "Original poster put back")
        store.save_state(state)
        job["ev"]["status"] = "; ".join(notes) or "Checked: poster already up to date"
        return result
    except Exception as e:
        job["ev"]["status"] = f"Failed: {engine.short_error(e)}"
        log.warning("webhook refresh of %s failed: %s", job["title"], e)
        return "retry"
    finally:
        engine._run_lock.release()


def process_due(now: float | None = None) -> int:
    """Run every job that's due. Returns how many ran."""
    now = now or time.time()
    with _cond:
        due = [(k, j) for k, j in _jobs.items() if j["due"] <= now]
    for key, job in due:
        res = refresh(job)
        with _cond:
            if _jobs.get(key) is not job:
                continue
            if job["due"] > now:  # a new event arrived while this ran: its own schedule stands
                continue
            if res == "busy":
                job["due"] = time.time() + BUSY_RETRY
                job["ev"]["status"] = "Waiting for the current run to finish"
                continue
            job["attempt"] += 1
            # an import that replaced a placeholder keeps checking: the real file shows up in Silo a little later
            again = res == "retry" or (res == "done" and job.get("placeholder"))
            if again and job["attempt"] < len(LADDER):
                job["due"] = time.time() + LADDER[job["attempt"]] - LADDER[job["attempt"] - 1]
                if res == "retry" and not job["ev"]["status"].startswith("Failed"):
                    mins = max(1, round((job["due"] - time.time()) / 60))
                    job["ev"]["status"] = f"Not on Silo yet. Trying again in {mins} min"
            else:
                if res == "retry" and not job["ev"]["status"].startswith("Failed"):
                    job["ev"]["status"] = "Not on Silo yet. The next scheduled run will pick it up"
                _jobs.pop(key, None)
    return len(due)


def pending() -> int:
    with _cond:
        return len(_jobs)


def worker() -> None:
    while True:
        try:
            process_due()
        except Exception as e:
            log.warning("webhooks: %s", e)
        with _cond:
            nxt = min((j["due"] for j in _jobs.values()), default=time.time() + 60)
            _cond.wait(timeout=max(1.0, min(60.0, nxt - time.time())))
