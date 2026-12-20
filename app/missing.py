"""Titles on a list that aren't on Silo.

A list collection can do two things with them:
  placeholders  a placeholder on Silo for each (see placeholders.py), tagged with a
                label such as "Request needed", so the collection shows the whole list
  grab          add them to Radarr or Sonarr and start a search, a few per run

Both need the title's TMDB id (movies) or TVDB id (shows), its name and year. Lists
don't always give those (Seerr gives only ids, Letterboxd only a name), so each one
is looked up once in Radarr or Sonarr and the answer is kept in /data/lookups.json.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime

from . import languages, store
from .sources import _session

log = logging.getLogger("placarrd")
LOOKUPS = "lookups.json"
LOOKUPS_PER_RUN = 40
GRAB_GRACE = 6 * 3600  # a released title just added (and searched for) gets this long to download before it needs a placeholder
LOOKUP_RETRY = 7 * 86400  # a title Radarr/Sonarr couldn't find is tried again after a week
TIMEOUT = 20


def defaults(m: dict | None) -> dict:
    m = m if isinstance(m, dict) else {}
    try:
        cap = max(0, min(int(m.get("max_per_run", 5)), 50))
    except (TypeError, ValueError):
        cap = 5
    try:
        most = max(1, min(int(m.get("max_placeholders", 50)), 100))
    except (TypeError, ValueError):
        most = 50
    return {"placeholders": m.get("placeholders") is True,
            "label": str(m.get("label") or "Not in library").strip()[:60] or "Not in library",
            "max_placeholders": most,
            "grab": m.get("grab") is True, "search": m.get("search", True) is not False, "max_per_run": cap,
            "radarr_profile": str(m.get("radarr_profile") or ""), "radarr_root": str(m.get("radarr_root") or ""),
            "sonarr_profile": str(m.get("sonarr_profile") or ""), "sonarr_root": str(m.get("sonarr_root") or "")}


def arr(cfg: dict, kind: str) -> dict | None:
    key = "radarr" if kind == "movie" else "sonarr"
    a = (cfg.get("sources") or {}).get(key) or {}
    return a if a.get("enabled") and a.get("url") and a.get("api_key") else None


class Arr:
    """The few Radarr/Sonarr calls this needs."""

    def __init__(self, conf: dict, kind: str):
        self.kind, self.base = kind, conf["url"].rstrip("/")
        self.s = _session({"X-Api-Key": conf["api_key"]})

    def get(self, path: str, **params):
        r = self.s.get(f"{self.base}/api/v3{path}", params=params, timeout=TIMEOUT)
        if not r.ok:
            raise RuntimeError(f"{'Radarr' if self.kind == 'movie' else 'Sonarr'}: HTTP {r.status_code}")
        return r.json()

    def post(self, path: str, body: dict):
        r = self.s.post(f"{self.base}/api/v3{path}", json=body, timeout=TIMEOUT)
        if not r.ok:
            try:
                msg = "; ".join(str(x.get("errorMessage")) for x in r.json() if isinstance(x, dict))
            except Exception:
                msg = ""
            raise RuntimeError(f"{'Radarr' if self.kind == 'movie' else 'Sonarr'}: HTTP {r.status_code} {msg}".strip())
        return r.json()

    def lookup(self, e: dict) -> dict | None:
        """The title as Radarr/Sonarr knows it, or None."""
        if self.kind == "movie":
            if e.get("tmdb_id"):
                got = self.get("/movie/lookup/tmdb", tmdbId=e["tmdb_id"])
                return got if isinstance(got, dict) and got.get("tmdbId") else None
            if e.get("imdb_id"):
                got = self.get("/movie/lookup/imdb", imdbId=e["imdb_id"])
                return got if isinstance(got, dict) and got.get("tmdbId") else None
            found = self.get("/movie/lookup", term=f"{e['title']} {e.get('year') or ''}".strip()) if e.get("title") else []
        else:
            for k, pre in (("tvdb_id", "tvdb"), ("tmdb_id", "tmdb"), ("imdb_id", "imdb")):
                if e.get(k):
                    found = self.get("/series/lookup", term=f"{pre}:{e[k]}")
                    if found:
                        return found[0]
            found = self.get("/series/lookup", term=e["title"]) if e.get("title") else []
        return _best(found, e)

    def options(self) -> dict:
        return {"profiles": [{"id": p["id"], "name": p.get("name")} for p in self.get("/qualityprofile")],
                "roots": [{"path": r["path"], "free": r.get("freeSpace")} for r in self.get("/rootfolder")]}

    def add(self, found: dict, m: dict) -> dict:
        p = "radarr" if self.kind == "movie" else "sonarr"
        opts = self.options()
        profile = int(m[f"{p}_profile"]) if m[f"{p}_profile"].isdigit() else (opts["profiles"][0]["id"] if opts["profiles"] else None)
        root = m[f"{p}_root"] or (opts["roots"][0]["path"] if opts["roots"] else None)
        if not profile or not root:
            raise RuntimeError(f"{'Radarr' if self.kind == 'movie' else 'Sonarr'} has no quality profile or root folder")
        body = {**found, "qualityProfileId": profile, "rootFolderPath": root, "monitored": True}
        body.pop("id", None)
        if self.kind == "movie":
            body["addOptions"] = {"searchForMovie": m["search"], "monitor": "movieOnly"}
            return self.post("/movie", body)
        body.update(seasonFolder=True, addOptions={"monitor": "all", "searchForMissingEpisodes": m["search"]})
        return self.post("/series", body)


def _norm(t) -> str:
    return "".join(ch for ch in str(t or "").lower() if ch.isalnum())


def _best(found, e: dict) -> dict | None:
    if not isinstance(found, list):
        return None
    want = _norm(e.get("title"))
    for f in found:
        if _norm(f.get("title")) == want and (not e.get("year") or abs(int(f.get("year") or 0) - int(e["year"])) <= 1):
            return f
    return None


def _out_date(kind: str, f: dict) -> str | None:
    """When it can be watched at home: a movie's digital release, a show's first air date."""
    return (f.get("digitalRelease") if kind == "movie" else f.get("firstAired")) or None


def is_out(got: dict, now: float | None = None) -> bool:
    """Out at home yet? Movies follow the digital release date; no date means not out."""
    when = got.get("out_at")
    if not when:
        return False
    try:
        t = datetime.fromisoformat(str(when).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return False
    return t <= (now or time.time())


def entry_key(e: dict) -> str:
    for k in ("tmdb_id", "tvdb_id", "imdb_id"):
        if e.get(k):
            return f"{e.get('kind') or 'any'}:{k}:{e[k]}"
    return f"{e.get('kind') or 'any'}:title:{_norm(e.get('title'))}:{e.get('year') or ''}"


class Resolver:
    """Finds missing titles in Radarr/Sonarr, remembering the answers."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        got = store._read(LOOKUPS, {})
        self.cache = got if isinstance(got, dict) else {}
        self.budget = LOOKUPS_PER_RUN
        self.clients, self.changed = {}, False

    def client(self, kind: str) -> Arr | None:
        if kind not in self.clients:
            conf = arr(self.cfg, kind)
            self.clients[kind] = Arr(conf, kind) if conf else None
        return self.clients[kind]

    def resolve(self, e: dict) -> dict | None:
        """{kind, id, title, year, ids, in_arr, found} for a list entry, or None if it can't be found (yet)."""
        key = entry_key(e)
        hit = self.cache.get(key)
        if hit and hit.get("found") and "out_at" not in hit and self.budget > 0:
            hit = None  # remembered before release dates were kept: look it up again
        if hit and (hit.get("found") or time.time() - hit.get("at", 0) < LOOKUP_RETRY):
            return hit if hit.get("found") else None
        kinds = [e["kind"]] if e.get("kind") else ["movie", "series"]
        if self.budget <= 0 or not any(self.client(k) for k in kinds):
            return None
        self.budget -= 1
        out = {"found": False, "at": time.time()}
        for kind in kinds:
            c = self.client(kind)
            if not c:
                continue
            try:
                f = c.lookup(e)
            except Exception as ex:
                log.info("lookup %s: %s", e.get("title") or key, ex)
                return None  # Radarr/Sonarr down: don't remember a miss
            if f:
                ident = f.get("tmdbId") if kind == "movie" else f.get("tvdbId")
                if ident:
                    ids = {k: str(v) for k, v in (("tmdb_id", f.get("tmdbId")), ("tvdb_id", f.get("tvdbId")),
                                                  ("imdb_id", f.get("imdbId"))) if v}
                    from .languages import code
                    out = {"found": True, "at": time.time(), "kind": kind, "id": str(ident), "title": f.get("title"),
                           "year": f.get("year"), "ids": ids, "in_arr": bool(f.get("id")), "lookup": f,
                           "language": code(f.get("originalLanguage")), "out_at": _out_date(kind, f)}
                    break
        self.cache[key] = out
        self.changed = True
        return out if out["found"] else None

    def save(self) -> None:
        if self.changed:
            slim = {k: {x: y for x, y in v.items() if x != "lookup"} for k, v in self.cache.items()}
            store._write(LOOKUPS, slim)


def handle(cfg: dict, col: dict, missing: list[dict], state: dict, dry: bool, say, resolver: Resolver) -> dict:
    """Look up a collection's missing titles; grab some if asked. Returns what the state keeps:
    {placeholders: [items for placeholders.py], grabbed: {key: time}, notes}"""
    from .collections import year_ok  # late: collections imports this module
    m = defaults(col.get("missing"))
    out = {"placeholders": [], "grabbed": dict(state.get("grabbed") or {})}
    if not (m["placeholders"] or m["grab"]):
        return out
    left = m["max_per_run"] if m["grab"] else 0
    for e in missing:
        if len(out["placeholders"]) >= m["max_placeholders"] and not left:
            break
        got = resolver.resolve(e)
        if not got:
            continue
        if not e.get("language") and got.get("language") and not languages.allowed(col, got["language"]):
            continue  # the list didn't say, Radarr/Sonarr did: not a language this collection wants
        if not e.get("year") and year_ok(col, got.get("year")) is False:
            continue  # the same for the release year
        key = f"{got['kind']}:{got['id']}"
        failed = False
        if left and not got.get("in_arr") and key not in out["grabbed"]:
            name = "Radarr" if got["kind"] == "movie" else "Sonarr"
            if dry:
                say(f"Collection {col['name']}: would add {got['title']} to {name}")
                left -= 1
                continue
            try:
                c = resolver.client(got["kind"])
                full = got.get("lookup") or c.lookup(e)
                c.add(full, m)
                out["grabbed"][key] = time.time()
                got["in_arr"] = True
                resolver.changed = True
                say(f"Collection {col['name']}: added {got['title']} to {name}" + (" and searched for it" if m["search"] else ""))
            except Exception as ex:
                if "HTTP 400" in str(ex) and "exist" in str(ex).lower():  # added by hand meanwhile
                    out["grabbed"][key] = time.time()
                else:
                    failed = True
                say(f"Collection {col['name']}: couldn't add {got['title']} to {name} ({ex})")
            left -= 1
        if m["placeholders"] and len(out["placeholders"]) < m["max_placeholders"] and not (not failed and arriving(m, got, out["grabbed"].get(key))):
            out["placeholders"].append({"kind": got["kind"], "id": got["id"], "title": got["title"], "year": got.get("year"),
                                        "ids": got["ids"], "reason": m["label"]})
    return out


def arriving(m: dict, got: dict, grabbed_at: float | None, now: float | None = None) -> bool:
    """Should this title download soon anyway, so a placeholder would only be replaced in minutes?
    Yes when Placarrd adds and searches for missing titles, the title is out (digital release passed), and Placarrd either
    adds it this run or a later one, or added it less than GRAB_GRACE ago. Titles that aren't out
    yet, or are still missing after the grace time, get a placeholder."""
    if not (m["grab"] and m["search"] and is_out(got, now)):
        return False
    if grabbed_at:
        return (now or time.time()) - grabbed_at < GRAB_GRACE
    return not got.get("in_arr")  # waiting for its turn to be added; one added by hand gets a placeholder


def placeholder_wanted(cfg: dict) -> dict:
    """Placeholders asked for by list collections, keyed like placeholders.py's own ({kind}:{id})."""
    from . import collections
    st = collections.load_state()
    on = {c.get("id") for c in cfg.get("collections") or []
          if isinstance(c, dict) and c.get("enabled", True) is not False and defaults(c.get("missing"))["placeholders"]}
    out = {}
    for key, ent in st.items():
        if key.split(":", 1)[0] not in on:
            continue
        for it in ent.get("placeholders") or []:
            k = f"{it['kind']}:{it['id']}"
            if k not in out:
                out[k] = {**it, "release": None, "release_type": None, "trailer": {}}
    return out
