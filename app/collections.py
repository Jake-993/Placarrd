"""Server collections on Silo, built from the same data and rules as overlays.

Two kinds:
  rules  Placarrd picks the titles (any field from any source), sorts and trims
         them, and keeps a manual Silo collection in step on every run.
  list   A TMDB chart, public TMDB list or MDBList list. Placarrd creates it as a
         Silo synced list once, and Silo keeps it up to date by itself.

Every collection Placarrd makes is tagged management_source="placarrd" with the
collection's id as management_key. Placarrd never edits or deletes anything else.
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from datetime import datetime, timezone

from . import store
from .templating import check

log = logging.getLogger("placarrd")
SOURCE = "placarrd"
STATE_FILE = "collections.json"
TMDB_PRESETS = {
    "trending": "Trending", "popular": "Popular", "top_rated": "Top rated", "now_playing": "Now playing",
    "upcoming": "Upcoming", "airing_today": "Airing today", "on_the_air": "On the air",
}


# ---------------------------------------------------------------- the config
def normalise(col: dict) -> dict:
    """Fill gaps so the rest of the code can trust the shape."""
    c = dict(col)
    c["name"] = str(c.get("name") or "Collection").strip()[:200] or "Collection"
    c["kind"] = "list" if c.get("kind") == "list" else "rules"
    c["enabled"] = c.get("enabled", True) is not False
    c["applies"] = c.get("applies") if c.get("applies") in ("movie", "series", "both") else "both"
    c["match"] = "any" if c.get("match") == "any" else "all"
    c["conditions"] = [x for x in c.get("conditions") or [] if isinstance(x, dict)]
    sort = c.get("sort") if isinstance(c.get("sort"), dict) else {}
    c["sort"] = {"field": str(sort.get("field") or ""), "dir": "desc" if sort.get("dir") == "desc" else "asc"}
    try:
        c["limit"] = max(0, min(int(c.get("limit", 50)), 1000))
    except (TypeError, ValueError):
        c["limit"] = 50
    c["libraries"] = [str(x) for x in c.get("libraries") or [] if x not in (None, "")]
    c["show_in_tab"] = c.get("show_in_tab", True) is not False
    c["hide_empty"] = c.get("hide_empty", True) is not False
    c["description"] = str(c.get("description") or "")[:1000]
    lst = c.get("list") if isinstance(c.get("list"), dict) else {}
    provider = lst.get("provider") if lst.get("provider") in ("tmdb", "tmdb-list", "mdblist") else "tmdb"
    c["list"] = {"provider": provider, "preset": lst.get("preset") if lst.get("preset") in TMDB_PRESETS else "trending",
                 "media_type": lst.get("media_type") if lst.get("media_type") in ("all", "movie", "tv") else "all",
                 "time_window": "week" if lst.get("time_window") == "week" else "day",
                 "url": str(lst.get("url") or "").strip(), "schedule": str(lst.get("schedule") or "daily")}
    return c


def starters() -> list[dict]:
    """Ready-made collections offered in the New menu. Each needs the source it names."""
    def rules(name, needs, conds, sort_field="", sort_dir="asc", applies="both", limit=50, match="all", about=""):
        return {"name": name, "kind": "rules", "needs": needs, "about": about, "applies": applies, "match": match,
                "conditions": conds, "sort": {"field": sort_field, "dir": sort_dir}, "limit": limit}

    def chart(name, preset, media="all", window="day", about=""):
        return {"name": name, "kind": "list", "needs": "silo", "about": about, "applies": "both",
                "list": {"provider": "tmdb", "preset": preset, "media_type": media, "time_window": window}, "limit": 50}

    c = lambda field, op, value="", value2=None: {"field": field, "op": op, "value": value, **({"value2": value2} if value2 is not None else {})}
    return [
        rules("Most watched this month", "tracearr", [c("tracearr.rank", "exists")], "tracearr.rank", limit=20,
              about="Ranked by plays across your servers (Tracearr)."),
        rules("Most watched on Plex", "tautulli", [c("tautulli.rank", "exists")], "tautulli.rank", limit=20,
              about="Ranked by Plex plays (Tautulli)."),
        rules("Coming soon", "placeholders", [c("placeholder.active", "true")], "placeholder.release_in",
              about="Your coming-soon placeholders, soonest first."),
        rules("Leaving soon", "maintainerr", [c("maintainerr.delete_in", "exists")], "maintainerr.delete_in",
              about="Titles Maintainerr is about to delete, soonest first."),
        rules("New seasons", "sonarr", [c("sonarr.premiered_ago", "lte", "14")], "sonarr.premiered_ago", applies="series",
              about="Shows whose latest season started in the last two weeks."),
        rules("Returning soon", "sonarr", [c("sonarr.premiere_in", "lte", "30")], "sonarr.premiere_in", applies="series",
              about="Shows with a new season in the next 30 days."),
        rules("Finales this week", "sonarr", [c("sonarr.finale_in", "lte", "7")], "sonarr.finale_in", applies="series"),
        rules("Trending in your library", "tmdb", [c("tmdb.trending_rank", "exists")], "tmdb.trending_rank", limit=20,
              about="Your titles on TMDB's trending list, in its order."),
        rules("Recently added movies", "silo", [c("silo.added_ago", "lte", "30")], "silo.added_ago", applies="movie", limit=30),
        rules("Critically acclaimed", "silo", [c("silo.rating_rt_critic", "gte", "90")], "silo.rating_rt_critic", "desc",
              about="Rotten Tomatoes critics score of 90 or more."),
        rules("Highly rated on IMDb", "silo", [c("silo.rating_imdb", "gte", "8")], "silo.rating_imdb", "desc"),
        rules("Tagged in Radarr", "radarr", [c("radarr.tags", "contains", "4k")], "silo.title", applies="movie", limit=0,
              about="Change the tag to any Radarr tag."),
        rules("Tagged in Sonarr", "sonarr", [c("sonarr.tags", "contains", "kids")], "silo.title", applies="series", limit=0,
              about="Change the tag to any Sonarr tag."),
        chart("Trending today (TMDB)", "trending", about="Silo keeps this TMDB chart up to date itself."),
        chart("Popular movies (TMDB)", "popular", "movie"),
        chart("Top rated movies (TMDB)", "top_rated", "movie"),
        chart("On the air (TMDB)", "on_the_air", "tv"),
        {"name": "A TMDB or MDBList list", "kind": "list", "needs": "silo", "applies": "both", "limit": 100,
         "about": "Paste a public list link. Silo keeps it up to date itself.",
         "list": {"provider": "mdblist", "url": ""}},
    ]


# ---------------------------------------------------------------- picking titles
def _sort_key(field: str, direction: str):
    def key(row):
        v = (row.get("fields") or {}).get(field)
        if isinstance(v, list):
            v = v[0] if v else None
        missing = v in (None, "")
        try:
            num = float(v)
            return (missing, 0, -num if direction == "desc" else num, "")
        except (TypeError, ValueError):
            text = str(v or "").lower()
            return (missing, 1, 0, text)
    return key


def pick(col: dict, rows: list[dict]) -> list[dict]:
    """The titles a rules collection holds today, in order."""
    col = normalise(col)
    conds = [x for x in col["conditions"] if x.get("field")]
    if col["kind"] != "rules" or not conds:
        return []
    libs = set(col["libraries"])
    out = []
    for r in rows:
        if col["applies"] != "both" and r.get("kind") != col["applies"]:
            continue
        if libs and r.get("library_ids") and not libs.intersection(r["library_ids"]):
            continue
        res = [check(x, r.get("fields") or {}) for x in conds]
        if all(res) if col["match"] == "all" else any(res):
            out.append(r)
    out.sort(key=lambda r: str(r.get("title") or "").lower())
    if col["sort"]["field"]:  # missing values last; ties stay in title order
        out.sort(key=_sort_key(col["sort"]["field"], col["sort"]["dir"]))
    return out[:col["limit"]] if col["limit"] else out


# ---------------------------------------------------------------- state
def load_state() -> dict:
    st = store._read(STATE_FILE, {})
    return st if isinstance(st, dict) else {}


def save_state(st: dict) -> None:
    with store._lock:
        store._write(STATE_FILE, st)


def _signature(col: dict) -> str:
    """What Silo was asked to import: a change means delete and import again."""
    blob = json.dumps({"l": col["list"], "lim": col["limit"], "libs": col["libraries"]}, sort_keys=True)
    return hashlib.sha1(blob.encode()).hexdigest()[:12]


SCHEDULES = {"hourly": "@hourly", "daily": "@daily", "weekly": "@weekly"}


# ---------------------------------------------------------------- the sync
class Sync:
    def __init__(self, cfg: dict, silo, rows: list[dict], dry: bool, say):
        self.cfg, self.silo, self.rows, self.dry, self.say = cfg, silo, rows, dry, say
        self.state = load_state()
        self.counts = {"created": 0, "updated": 0, "unchanged": 0, "removed": 0, "failed": 0}
        self._libraries = None

    def libraries(self) -> list[dict]:
        if self._libraries is None:
            try:
                self._libraries = self.silo.libraries()
            except Exception as e:
                self.say(f"Collections: couldn't list Silo's libraries ({e})")
                self._libraries = []
        return self._libraries

    def library_ids_for(self, col: dict, members: list[dict], existing: dict | None) -> list[str]:
        if col["libraries"]:
            return col["libraries"]
        ids = []
        for r in members:
            for lid in r.get("library_ids") or []:
                if lid not in ids:
                    ids.append(lid)
        if ids:
            return ids
        if existing and existing.get("library_ids"):
            return [str(x) for x in existing["library_ids"]]
        want = {"movie": ("movie", "movies"), "series": ("series", "tv", "show", "shows")}.get(col["applies"])
        libs = self.libraries()
        return [l["id"] for l in libs if not want or str(l["type"]).lower() in want] or [l["id"] for l in libs][:1]

    def run(self) -> dict:
        cols = [normalise(c) for c in self.cfg.get("collections") or [] if isinstance(c, dict) and c.get("id")]
        try:
            existing = [c for c in self.silo.admin_collections() if c.get("management_source") == SOURCE]
        except Exception as e:
            self.say(f"Collections skipped: couldn't read Silo's collections ({e})")
            return self.counts
        by_key = {}
        for c in existing:
            by_key.setdefault(str(c.get("management_key") or ""), []).append(c)
        wanted = {c["id"] for c in cols if c["enabled"]}
        # anything of ours that no longer has a collection here (deleted or switched off) goes
        for key, found in by_key.items():
            if key not in wanted:
                for c in found:
                    self._remove(c, key)
        for col in cols:
            if not col["enabled"]:
                continue
            found = by_key.get(col["id"]) or []
            for extra in found[1:]:  # a duplicate from an interrupted run
                self._remove(extra, col["id"])
            try:
                if col["kind"] == "list":
                    self._sync_list(col, found[0] if found else None)
                else:
                    self._sync_rules(col, found[0] if found else None)
            except Exception as e:
                self.counts["failed"] += 1
                self.say(f"Collection {col['name']} failed: {e}")
                self._note(col["id"], error=str(e))
        if not self.dry:
            for key in list(self.state):
                if key not in wanted:
                    self.state.pop(key)
            save_state(self.state)
        return self.counts

    def _note(self, key: str, **kw) -> None:
        if self.dry:
            return
        entry = self.state.setdefault(key, {})
        entry.update(kw)
        if "error" not in kw:
            entry.pop("error", None)
        entry["checked"] = datetime.now(timezone.utc).isoformat()

    def _remove(self, silo_col: dict, key: str) -> None:
        title = silo_col.get("title") or key
        if self.dry:
            self.say(f"Collection {title}: would be removed from Silo")
            return
        try:
            self.silo.delete_collection(str(silo_col["id"]))
            self.counts["removed"] += 1
            self.say(f"Collection {title}: removed from Silo")
        except Exception as e:
            if getattr(e, "status", None) == 409:  # a Home or library row still shows it: hide it instead
                try:
                    if silo_col.get("visibility") != "hidden":
                        self.silo.update_collection(str(silo_col["id"]), {"visibility": "hidden"})
                    self.say(f"Collection {title}: hidden (a Home or library row still uses it, so Silo won't delete it)")
                    return
                except Exception as e2:
                    e = e2
            self.counts["failed"] += 1
            self.say(f"Collection {title}: couldn't remove it ({e})")

    def _visibility(self, col: dict, count: int) -> str:
        if not col["show_in_tab"] or (count == 0 and col["hide_empty"]):
            return "hidden"
        return "visible"

    def _sync_rules(self, col: dict, found: dict | None) -> None:
        members = pick(col, self.rows)
        ids = [str(r["content_id"]) for r in members]
        vis = self._visibility(col, len(ids))
        if not found and not ids and col["hide_empty"]:
            self.counts["unchanged"] += 1
            self._note(col["id"], count=0, silo_id=None)
            self.say(f"Collection {col['name']}: nothing matches yet, so it isn't on Silo")
            return
        libs = self.library_ids_for(col, members, found)
        if self.dry:
            self.say(f"Collection {col['name']}: would hold {len(ids)} titles" + (" (hidden)" if vis == "hidden" else ""))
            return
        changed = created = False
        if not found:
            found = self.silo.create_collection({
                "title": col["name"], "description": col["description"], "collection_type": "manual",
                "library_ids": libs, "visibility": vis,
                "management_source": SOURCE, "management_key": col["id"]})
            created = True
            current = []
        else:
            patch = {}
            if found.get("title") != col["name"]:
                patch["title"] = col["name"]
            if (found.get("description") or "") != col["description"]:
                patch["description"] = col["description"]
            if found.get("visibility") != vis:
                patch["visibility"] = vis
            if sorted(map(str, found.get("library_ids") or [])) != sorted(libs):
                patch["library_ids"] = libs
            if patch:
                self.silo.update_collection(str(found["id"]), patch)
                changed = True
            current = self.silo.collection_members(str(found["id"]))
        sid = str(found["id"])
        want = set(ids)
        for item in current:
            if item not in want:
                self.silo.remove_member(sid, item)
                changed = True
        have = [i for i in current if i in want]
        for item in ids:
            if item not in have:
                self.silo.add_member(sid, item)
                have.append(item)
                changed = True
        if ids and have != ids:
            self.silo.order_members(sid, ids)
            changed = True
        if created:
            self.counts["created"] += 1
            self.say(f"Collection {col['name']}: created on Silo with {len(ids)} titles")
        elif changed:
            self.counts["updated"] += 1
            self.say(f"Collection {col['name']}: now {len(ids)} titles")
        else:
            self.counts["unchanged"] += 1
        self._note(col["id"], count=len(ids), silo_id=sid, synced=datetime.now(timezone.utc).isoformat())

    def _sync_list(self, col: dict, found: dict | None) -> None:
        sig = _signature(col)
        prev = self.state.get(col["id"]) or {}
        lst = col["list"]
        if lst["provider"] != "tmdb" and not lst["url"]:
            raise ValueError("paste a list link first")
        if found and prev.get("sig") and prev["sig"] != sig:
            # the list itself changed: Silo can't re-point an import, so start it again
            self._remove(found, col["id"])
            found = None
        if self.dry:
            self.say(f"Collection {col['name']}: " + ("would be imported by Silo" if not found else "kept up to date by Silo"))
            return
        if not found:
            libs = self.library_ids_for(col, [], None)
            body = {"title": col["name"], "description": col["description"], "library_ids": libs,
                    "management_source": SOURCE, "management_key": col["id"],
                    "sync_schedule": SCHEDULES.get(lst["schedule"], "@daily")}
            if col["limit"]:
                body["limit"] = col["limit"]
            if lst["provider"] == "tmdb":
                body.update(preset=lst["preset"], media_type=lst["media_type"])
                if lst["preset"] == "trending":
                    body["time_window"] = lst["time_window"]
            else:
                body["url"] = lst["url"]
            found = self.silo.import_collection(lst["provider"], body)
            self.counts["created"] += 1
            self.say(f"Collection {col['name']}: imported by Silo")
            created = True
        else:
            created = False
        vis = "visible" if col["show_in_tab"] else "hidden"
        patch = {}
        if found.get("title") != col["name"]:
            patch["title"] = col["name"]
        if found.get("visibility") and found.get("visibility") != vis:
            patch["visibility"] = vis
        if (found.get("description") or "") != col["description"]:
            patch["description"] = col["description"]
        if patch:
            self.silo.update_collection(str(found["id"]), patch)
            self.counts["updated"] += 1
        elif not created:
            self.counts["unchanged"] += 1
        self._note(col["id"], silo_id=str(found.get("id") or ""), sig=sig, count=found.get("item_count"),
                   synced=datetime.now(timezone.utc).isoformat(),
                   **({"error": found["last_sync_message"]} if found.get("last_sync_status") == "failed" and found.get("last_sync_message") else {}))


def sync(cfg: dict, silo, rows: list[dict], dry: bool, say) -> dict:
    if not cfg.get("collections") and not load_state():
        return {}
    started = time.time()
    counts = Sync(cfg, silo, rows, dry, say).run()
    done = ", ".join(f"{v} {k}" for k, v in counts.items() if v)
    say(f"Collections done in {time.time() - started:.0f}s" + (f": {done}" if done else ""))
    return counts
