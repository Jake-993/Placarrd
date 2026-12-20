"""Server collections on Silo, built from the same data and rules as overlays.

Two kinds:
  rules  Placarrd picks the titles (any field from any source), sorts and trims
         them, and keeps a manual Silo collection in step on every run.
  list   Either a list Silo imports and keeps up to date itself (a TMDB chart,
         a public TMDB list or an MDBList list), or a list Placarrd reads with
         the user's own key (Trakt, Simkl, Seerr, IMDb, Letterboxd, see lists.py).
         Placarrd matches those to titles on Silo and keeps a manual Silo
         collection in the list's order.

Every collection Placarrd makes carries a marker slug, "placarrd-<collection id>" (Silo keeps
management_source/management_key only for its own managed modes, so those can't be relied on).
Placarrd never edits or deletes anything else. A collection Silo already has under the same
name is only taken over when the user says so (col["adopt"] = its Silo id).
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from datetime import date, datetime, timezone

from . import blocklist, languages, lists, missing as missing_titles, posters, store
from .clients import ApiError
from .templating import check

log = logging.getLogger("placarrd")
SOURCE = "placarrd"
MARK = "placarrd-"  # the slug prefix that marks a Silo collection as Placarrd's


def _slugify(text: str) -> str:
    """As Silo makes slugs: lower case, runs of anything else become one hyphen."""
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")


def marker(key: str) -> str:
    """The slug Placarrd gives the Silo collection for this key ("<id>" or "<id>:<person>")."""
    return MARK + _slugify(key)


def has_marker(c: dict, key: str) -> bool:
    slug, m = str(c.get("slug") or ""), marker(key)
    return slug == m or re.fullmatch(re.escape(m) + r"-\d+", slug) is not None


def ours(silo_cols: list[dict], keys, state: dict) -> dict[str, list[dict]]:
    """Placarrd's collections on Silo, by key: by marker slug, by the Silo id we noted when we made
    it, or by management fields (where Silo keeps them). A marked one whose key we no longer know
    is returned under its slug, so it gets cleaned up."""
    keys = set(keys) | set(state)
    by_mark = {marker(k): k for k in keys}
    by_sid = {str(v.get("silo_id")): k for k, v in state.items() if isinstance(v, dict) and v.get("silo_id")}
    out: dict[str, list[dict]] = {}
    for c in silo_cols:
        key = None
        slug = str(c.get("slug") or "")
        if c.get("management_source") == SOURCE and c.get("management_key"):
            key = str(c["management_key"])
        elif slug.startswith(MARK):
            key = by_mark.get(slug) or by_mark.get(re.sub(r"-\d+$", "", slug)) or slug
        elif str(c.get("id")) in by_sid:
            key = by_sid[str(c["id"])]
        if key:
            out.setdefault(key, []).append(c)
    return out


def name_taken(err: Exception) -> bool:
    return getattr(err, "status", None) in (409, 422) and "name" in str(err).lower()
STATE_FILE = "collections.json"
IMPORTED = ("tmdb", "tmdb-list", "mdblist")  # lists Silo imports and refreshes itself
LEGACY_HOURS = {"hourly": 1, "daily": 24, "weekly": 168}  # the old named schedules
MAX_HOURS = 720


def every_hours(lst: dict) -> int:
    """How many hours between reads of a list: list.hours, else the old named schedule, else a day."""
    try:
        n = int(float(lst.get("hours")))
    except (TypeError, ValueError):
        n = LEGACY_HOURS.get(lst.get("schedule"), 24)
    return max(1, min(MAX_HOURS, n))


def cron_for(hours: int) -> str:
    """A five-field cron for Silo's own synced lists (Silo takes no @hourly-style names)."""
    if hours < 24:
        return f"0 */{hours} * * *" if hours > 1 else "0 * * * *"
    days = round(hours / 24)
    if days == 7:
        return "0 3 * * 1"
    return "0 3 * * *" if days <= 1 else f"0 3 */{min(days, 31)} * *"
LIST_CACHE = "lists.json"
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
    rows = c.get("rows") if isinstance(c.get("rows"), dict) else {}
    try:
        size = max(1, min(int(rows.get("size") or 20), 500))
    except (TypeError, ValueError):
        size = 20
    c["rows"] = {"home": rows.get("home") is True, "library_pages": rows.get("library_pages") is True,
                 "hero": rows.get("hero") is True, "size": size, "title": str(rows.get("title") or "")[:200]}
    win = c.get("window") if isinstance(c.get("window"), dict) else {}
    ranges = []
    for r in win.get("ranges") or []:
        if isinstance(r, dict) and _day(r.get("start")) and _day(r.get("end")):
            ranges.append({"start": str(r["start"]).strip(), "end": str(r["end"]).strip()})
    days = sorted({int(d) for d in win.get("days") or [] if str(d).isdigit() and 0 <= int(d) <= 6})
    c["window"] = {"mode": win.get("mode") if win.get("mode") in ("always", "dates", "weekdays") else "always",
                   "ranges": ranges, "days": days}
    lst = c.get("list") if isinstance(c.get("list"), dict) else {}
    provider = lst.get("provider") if lst.get("provider") in IMPORTED or lst.get("provider") in lists.PROVIDERS else "tmdb"
    presets = TMDB_PRESETS if provider == "tmdb" else lists.PROVIDERS.get(provider, {}).get("presets", {})
    preset = lst.get("preset") if lst.get("preset") in presets else next(iter(presets), "")
    c["list"] = {"provider": provider, "preset": preset,
                 "media_type": lst.get("media_type") if lst.get("media_type") in ("all", "movie", "tv") else "all",
                 "time_window": "week" if lst.get("time_window") == "week" else "day",
                 "url": str(lst.get("url") or "").strip(),
                 "hours": every_hours(lst),
                 "status": lst.get("status") if lst.get("status") in lists.SEERR_STATUS else "all"}
    c["missing"] = missing_titles.defaults(c.get("missing"))
    c["languages"] = sorted({x for x in (languages.code(v) for v in c.get("languages") or []) if x})
    c["adopt"] = str(c.get("adopt") or "")
    g = c.get("genres") if isinstance(c.get("genres"), dict) else {}
    c["genres"] = {k: sorted({str(x).strip() for x in g.get(k) or [] if str(x).strip()}, key=str.lower) for k in ("include", "exclude")}
    c["poster"] = c.get("poster") if c.get("poster") in posters.MODES else "auto"
    c["languages_mode"] = "not" if c.get("languages_mode") == "not" else "only"
    c["years"] = years(c.get("years"))
    if provider in lists.PROVIDERS:  # Placarrd reads only what the collection is for
        c["list"]["media_type"] = {"movie": "movie", "series": "tv"}.get(c["applies"], "all")
    return c


def read_by_placarrd(col: dict) -> bool:
    """A list Placarrd reads itself (rather than one Silo imports)."""
    return col["kind"] == "list" and col["list"]["provider"] in lists.PROVIDERS


def per_user(col: dict) -> bool:
    return read_by_placarrd(col) and col["list"]["provider"] == "seerr" and col["list"]["preset"] == "per_user"


def _day(text) -> tuple[int, int] | None:
    """'05-12' (5 December) → (12, 5), as (month, day) so it sorts through the year."""
    try:
        d, m = (int(x) for x in str(text).strip().split("-"))
        date(2024, m, d)  # a leap year, so 29-02 is allowed
        return m, d
    except (TypeError, ValueError):
        return None


def active(col: dict, today: date) -> bool:
    """Whether a collection's date or weekday window is open today."""
    w = col["window"]
    if w["mode"] == "weekdays":
        return today.weekday() in w["days"]
    if w["mode"] == "dates":
        md = (today.month, today.day)
        for r in w["ranges"]:
            a, b = _day(r["start"]), _day(r["end"])
            if (a <= md <= b) if a <= b else (md >= a or md <= b):  # a range can run over New Year
                return True
        return False
    return True


def starters() -> list[dict]:
    """Ready-made collections offered in the New menu. Each needs the source it names."""
    def rules(name, needs, conds, sort_field="", sort_dir="asc", applies="both", limit=50, match="all", about=""):
        return {"name": name, "kind": "rules", "needs": needs, "about": about, "applies": applies, "match": match,
                "conditions": conds, "sort": {"field": sort_field, "dir": sort_dir}, "limit": limit}

    def chart(name, preset, media="all", window="day", about=""):
        return {"name": name, "kind": "list", "needs": "silo", "about": about, "applies": "both",
                "list": {"provider": "tmdb", "preset": preset, "media_type": media, "time_window": window}, "limit": 50}

    def read(name, needs, preset, provider=None, applies="both", limit=50, about="", **kw):
        return {"name": name, "kind": "list", "needs": needs, "about": about, "applies": applies, "limit": limit,
                "list": {"provider": provider or needs, "preset": preset, "media_type": "all"}, **kw}

    c = lambda field, op, value="", value2=None: {"field": field, "op": op, "value": value, **({"value2": value2} if value2 is not None else {})}
    return [
        rules("Most watched this month", "tracearr", [c("tracearr.rank", "exists")], "tracearr.rank", limit=20,
              about="Ranked by plays across your servers (Tracearr)."),
        rules("Most watched (Tautulli)", "tautulli", [c("tautulli.rank", "exists")], "tautulli.rank", limit=20,
              about="Ranked by plays in Tautulli."),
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
        read("Trending on Trakt", "trakt", "trending", about="Trakt's trending movies and shows that you have."),
        read("Most anticipated (Trakt)", "trakt", "anticipated", about="The most anticipated titles on Trakt that you already have."),
        read("Box office (Trakt)", "trakt", "boxoffice", applies="movie", limit=10, about="This weekend's top 10 at the box office."),
        read("A Trakt list", "trakt", "list", about="Any public Trakt list or watchlist.", limit=0),
        read("Trending on Simkl", "simkl", "week", about="Simkl's trending this week."),
        read("Recently requested", "seerr", "everyone", limit=30, about="Everyone's Seerr requests that have arrived, newest first."),
        read("{user}'s requests", "seerr", "per_user", limit=0, label="Each person's requests",
             about="A collection for each person, holding what they asked for in Seerr."),
        read("IMDb Top 250", "silo", "top", provider="imdb", applies="movie", limit=0, about="The IMDb Top 250 movies you have, in rank order."),
        read("Popular on IMDb", "silo", "moviemeter", provider="imdb", applies="movie", about="IMDb's most popular movies right now."),
        read("An IMDb list", "silo", "list", provider="imdb", limit=0, about="Any public IMDb list or watchlist."),
        read("A Letterboxd list", "silo", "list", provider="letterboxd", applies="movie", limit=0,
             about="Any public Letterboxd list or watchlist."),
    ]


# ---------------------------------------------------------------- picking titles
def _genre_set(values) -> set[str]:
    return {_slugify(v) for v in (values if isinstance(values, list) else [values] if values else []) if v}


def genre_ok(col: dict, genres) -> bool | None:
    """Whether a title's genres pass the collection's genre filter. None when the genres aren't known
    (the title passes, as with language)."""
    g = col.get("genres") or {}
    inc, exc = _genre_set(g.get("include")), _genre_set(g.get("exclude"))
    if not inc and not exc:
        return True
    have = _genre_set(genres)
    if not have:
        return None
    return (not inc or bool(inc & have)) and not (exc & have)


YEAR_MIN, YEAR_MAX = 1870, 2200


def _year(v) -> int | None:
    try:
        y = int(str(v).strip()[:4]) if v not in (None, "", True, False) else None
    except (TypeError, ValueError):
        return None
    return y if y is not None and YEAR_MIN <= y <= YEAR_MAX else None


def years(raw) -> dict:
    """The release year filter: {"from": year or None, "to": year or None}, both inclusive.
    Given the wrong way round, the two are swapped."""
    raw = raw if isinstance(raw, dict) else {}
    a, b = _year(raw.get("from")), _year(raw.get("to"))
    if a and b and a > b:
        a, b = b, a
    return {"from": a, "to": b}


def year_ok(col: dict, year) -> bool | None:
    """Whether a title's release year passes the collection's year filter. None when the year
    isn't known (the title passes, as with language and genres)."""
    y = col.get("years") or {}
    lo, hi = y.get("from"), y.get("to")
    if not lo and not hi:
        return True
    have = _year(year)
    if have is None:
        return None
    return (not lo or have >= lo) and (not hi or have <= hi)


def lang_ok(col: dict, lang) -> bool:
    """Whether a title's original language passes the collection's filter. Unknown passes."""
    return languages.allowed(col, lang)


def fnv(text: str) -> int:
    """FNV-1a, 32 bit: the same number in the browser's preview."""
    h = 0x811C9DC5
    for b in text.encode():
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return h


def order(col: dict, rows: list[dict], today: date | None = None) -> list[dict]:
    """Sort a collection's titles by its sort setting. Random is shuffled once a day, so it's
    stable between runs. No field keeps the order given (title order, or the list's order)."""
    f, d = col["sort"]["field"], col["sort"]["dir"]
    if f == "random":
        day = (today or date.today()).isoformat()
        return sorted(rows, key=lambda r: fnv(f"{col.get('id', '')}:{day}:{r['content_id']}"))
    if f:  # missing values last; ties keep their order
        return sorted(rows, key=_sort_key(f, d))
    return rows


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


def pick(col: dict, rows: list[dict], today: date | None = None) -> list[dict]:
    """The titles a rules collection holds today, in order."""
    col = normalise(col)
    conds = [x for x in col["conditions"] if x.get("field")]
    if col["kind"] != "rules" or not conds:
        return []
    libs = set(col["libraries"])
    block = blocklist.Blocker(col.get("id") or "")
    out = []
    for r in rows:
        if col["applies"] != "both" and r.get("kind") != col["applies"]:
            continue
        if libs and r.get("library_ids") and not libs.intersection(r["library_ids"]):
            continue
        if not lang_ok(col, (r.get("fields") or {}).get("silo.language")):
            continue
        if genre_ok(col, (r.get("fields") or {}).get("silo.genres")) is False or block.blocked(r):
            continue
        if year_ok(col, _row_year(r)) is False:
            continue
        res = [check(x, r.get("fields") or {}) for x in conds]
        if all(res) if col["match"] == "all" else any(res):
            out.append(r)
    out.sort(key=lambda r: str(r.get("title") or "").lower())
    out = order(col, out, today)
    return out[:col["limit"]] if col["limit"] else out


def _row_year(r: dict):
    return r.get("year") or (r.get("fields") or {}).get("silo.year")


def whole_list(col: dict) -> bool:
    """The collection holds the whole list: titles not on Silo are there as placeholders."""
    return bool((col.get("missing") or {}).get("placeholders"))


def pick_slots(col: dict, rows: list[dict], entries: list[dict]) -> list[tuple[dict, dict | None]]:
    """The list's titles that pass the collection's filters, in the list's order, each with its title
    on Silo (None when Silo doesn't have it). When the collection holds the whole list, its limit
    counts every title, on Silo or not, so this stops at the limit."""
    libs = set(col["libraries"])
    pool = [r for r in rows if (col["applies"] == "both" or r.get("kind") == col["applies"])
            and not (libs and r.get("library_ids") and not libs.intersection(r["library_ids"]))]
    match = lists.Matcher(pool)
    cap = col["limit"] if whole_list(col) and col["limit"] else 0
    block = blocklist.Blocker(col.get("id") or "")
    slots, seen = [], set()
    for e in entries:
        if cap and len(slots) >= cap:
            break
        if col["applies"] != "both" and e.get("kind") and e["kind"] != col["applies"]:
            continue
        if not lang_ok(col, e.get("language")):  # the list says which language it's in
            continue
        list_genres = genre_ok(col, e.get("genres"))
        if list_genres is False or block.blocked(e):
            continue
        list_year = year_ok(col, e.get("year"))  # the list's year for the title, else Silo's
        if list_year is False:
            continue
        r = match.find(e)
        if r is not None:
            if not e.get("language") and not lang_ok(col, (r.get("fields") or {}).get("silo.language")):
                continue  # the list didn't say: Silo's (or Radarr's / Sonarr's) language
            if list_genres is None and genre_ok(col, (r.get("fields") or {}).get("silo.genres")) is False:
                continue
            if list_year is None and year_ok(col, _row_year(r)) is False:
                continue
            if block.blocked(r):
                continue
            if r["content_id"] in seen:
                continue
            seen.add(r["content_id"])
        slots.append((e, r))
    return slots


def pick_list(col: dict, rows: list[dict], entries: list[dict], today: date | None = None) -> tuple[list[dict], list[dict]]:
    """Titles on Silo from a list, in the list's order, and the list's titles that aren't on Silo."""
    members, missing = [], []
    for e, r in pick_slots(col, rows, entries):
        if r is None:
            missing.append(e)
            continue
        if (r.get("fields") or {}).get("placeholder.active"):
            missing.append(e)  # only a placeholder is on Silo: it shows in the collection but still isn't there
        members.append(r)
    members = order(col, members, today)
    return (members[:col["limit"]] if col["limit"] else members), missing


def _list_sig(col: dict) -> str:
    lst = col["list"]
    blob = json.dumps({k: lst.get(k) for k in ("provider", "preset", "media_type", "url", "status")}, sort_keys=True)
    return hashlib.sha1(blob.encode()).hexdigest()[:12]


def read_list(col: dict, sources: dict, force: bool = False) -> dict:
    """The entries of a list Placarrd reads, re-read when the schedule says so.
    Returns {entries, read (unix time), error}. A failed read falls back to the last good one."""
    cache = store._read(LIST_CACHE, {})
    cache = cache if isinstance(cache, dict) else {}
    sig = _list_sig(col)
    had = cache.get(col["id"]) if isinstance(cache.get(col["id"]), dict) else {}
    had = had if had.get("sig") == sig else {}
    if had and not force and time.time() - had.get("read", 0) < col["list"]["hours"] * 3600 - 60:
        return {"entries": had.get("entries") or [], "read": had.get("read"), "error": None}
    try:
        entries = lists.read(col["list"], sources, max(col["limit"] or 0, 100))
    except Exception as e:
        if had:
            return {"entries": had.get("entries") or [], "read": had.get("read"), "error": str(e)}
        raise
    now = time.time()
    with store._lock:
        cache = store._read(LIST_CACHE, {})
        cache = cache if isinstance(cache, dict) else {}
        cache[col["id"]] = {"sig": sig, "read": now, "entries": entries}
        store._write(LIST_CACHE, cache)
    return {"entries": entries, "read": now, "error": None}


def forget_lists(keep: set[str]) -> None:
    cache = store._read(LIST_CACHE, {})
    if isinstance(cache, dict) and set(cache) - keep:
        with store._lock:
            store._write(LIST_CACHE, {k: v for k, v in cache.items() if k in keep})


def by_person(entries: list[dict]) -> dict[str, dict]:
    """Seerr entries grouped by who asked for them, in first-request order."""
    out = {}
    for e in entries:
        u = e.get("user") or {"id": "unknown", "name": "Someone"}
        out.setdefault(str(u["id"]), {"name": u.get("name") or "Someone", "entries": []})["entries"].append(e)
    return out


def person_title(col: dict, name: str) -> str:
    return col["name"].replace("{user}", name) if "{user}" in col["name"] else f"{col['name']}: {name}"


def _brief(e: dict) -> dict:
    return {k: e.get(k) for k in ("kind", "title", "year", "tmdb_id", "tvdb_id", "imdb_id", "language") if e.get(k)} | \
        ({"user": e["user"]["name"]} if e.get("user") else {})


# ---------------------------------------------------------------- state
def load_state() -> dict:
    st = store._read(STATE_FILE, {})
    return st if isinstance(st, dict) else {}


def save_state(st: dict) -> None:
    with store._lock:
        store._write(STATE_FILE, st)


def _signature(col: dict, legacy: bool = False) -> str:
    """What Silo was asked to import: a change means delete and import again. How often it
    syncs isn't part of it (that's patched in place). legacy: as signed before list.hours."""
    lst = {k: v for k, v in col["list"].items() if k != "hours"}
    if legacy:
        lst["schedule"] = {v: k for k, v in LEGACY_HOURS.items()}.get(col["list"]["hours"], "daily")
    blob = json.dumps({"l": lst, "lim": col["limit"], "libs": col["libraries"]}, sort_keys=True)
    return hashlib.sha1(blob.encode()).hexdigest()[:12]



# ---------------------------------------------------------------- the sync
class Sync:
    def __init__(self, cfg: dict, silo, rows: list[dict], dry: bool, say):
        self.cfg, self.silo, self.rows, self.dry, self.say = cfg, silo, rows, dry, say
        self.state = load_state()
        self.counts = {"created": 0, "updated": 0, "unchanged": 0, "removed": 0, "failed": 0}
        self._libraries = None
        self._sections = {}
        self.resolver = missing_titles.Resolver(cfg)
        from .sources import safe_zone
        self.today = datetime.now(safe_zone(cfg.get("timezone"))).date()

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
            self.everything = self.silo.admin_collections()
        except Exception as e:
            self.say(f"Collections skipped: couldn't read Silo's collections ({e})")
            return self.counts
        by_key = ours(self.everything, [c["id"] for c in cols], self.state)
        for col in cols:  # one the user chose to take over: Silo's collection with the same name
            sid = str(col.get("adopt") or "")
            if col["enabled"] and sid and not by_key.get(col["id"]) and not per_user(col):
                got = next((c for c in self.everything if str(c.get("id")) == sid), None)
                if got:
                    by_key[col["id"]] = [got]
                    if not self.dry:
                        self.say(f"Collection {col['name']}: now using Silo's existing collection “{got.get('title')}”")
        wanted = {c["id"] for c in cols if c["enabled"]}
        # anything of ours that no longer has a collection here (deleted or switched off) goes.
        # A per-person collection is keyed "<id>:<person>".
        for key, found in by_key.items():
            if key.split(":", 1)[0] not in wanted:
                for c in found:
                    self._remove(c, key)
        for col in cols:
            if not col["enabled"]:
                continue
            found = by_key.get(col["id"]) or []
            people = {k.split(":", 1)[1]: v for k, v in by_key.items() if k.startswith(col["id"] + ":")}
            if per_user(col):  # one collection per person instead of one for everyone
                for c in found:
                    self._remove(c, col["id"])
                found = []
            else:
                for pid, cs in people.items():
                    for c in cs:
                        self._remove(c, f"{col['id']}:{pid}")
            for extra in found[1:]:  # a duplicate from an interrupted run
                self._remove(extra, col["id"], drop_rows=False)
            try:
                if per_user(col):
                    self._sync_people(col, people)
                elif read_by_placarrd(col):
                    self._sync_read(col, found[0] if found else None)
                elif col["kind"] == "list":
                    self._sync_list(col, found[0] if found else None)
                else:
                    self._sync_rules(col, found[0] if found else None)
            except Exception as e:
                self.counts["failed"] += 1
                self.say(f"Collection {col['name']} failed: {e}")
                self._note(col["id"], error=str(e))
        if not self.dry:
            for key in list(self.state):
                if key.split(":", 1)[0] not in wanted:
                    self.state.pop(key)
            save_state(self.state)
            forget_lists({c["id"] for c in cols if read_by_placarrd(c)})
            self.resolver.save()
        return self.counts

    def _name_clash(self, col: dict, key: str, title: str, err: Exception) -> None:
        """Silo already has a collection with this name that isn't marked as ours: note it, so the
        editor can offer to take it over. Never taken over without being asked."""
        if not name_taken(err):
            return
        want = title.strip().casefold()
        same = [c for c in getattr(self, "everything", []) if str(c.get("title") or "").strip().casefold() == want]
        if same:
            self._note(key, conflict={"silo_id": str(same[0]["id"]), "title": same[0].get("title") or title,
                                      "items": same[0].get("item_count")})
        raise ApiError(f"Silo already has a collection called “{title}”. Open this collection in Placarrd "
                       "to use that one, or rename this one") from err

    def _sync_poster(self, col: dict, sid: str, key: str, title: str, created: bool) -> None:
        """Give the Silo collection its poster: generated, uploaded, or Silo's own. Sent only when it changes."""
        if self.dry or not sid:
            return
        prev = (self.state.get(key) or {}).get("poster_sig")
        try:
            want = posters.for_collection(col, title, key)
            if want is None:
                if prev and not created:
                    self.silo.clear_collection_poster(sid)
                    self._note(key, poster_sig=None)
                return
            data, sig = want
            if created or sig != prev:
                self.silo.set_collection_poster(sid, data)
                self._note(key, poster_sig=sig)
        except Exception as e:  # a poster problem shouldn't fail the collection
            log.warning("collection %s poster: %s", title, e)
            self.say(f"Collection {title}: couldn't set its poster ({e})")

    def _note(self, key: str, **kw) -> None:
        if self.dry:
            return
        entry = self.state.setdefault(key, {})
        entry.update(kw)
        if "error" not in kw:
            entry.pop("error", None)
        if "conflict" not in kw and "error" not in kw:
            entry.pop("conflict", None)
        entry["checked"] = datetime.now(timezone.utc).isoformat()

    def _remove(self, silo_col: dict, key: str, drop_rows: bool = True) -> None:
        title = silo_col.get("title") or key
        if self.dry:
            self.say(f"Collection {title}: would be removed from Silo")
            return
        if drop_rows:  # Silo won't delete a collection a row still shows, so our rows go first
            for sec_id in ((self.state.get(key) or {}).get("rows") or {}).values():
                try:
                    self.silo.delete_section(str(sec_id))
                except Exception as e:
                    self.say(f"Collection {title}: couldn't remove a row ({e})")
            (self.state.get(key) or {}).pop("rows", None)
        try:
            self.silo.delete_collection(str(silo_col["id"]))
            if ":" in key:  # one person's collection: nothing else keeps its state
                self.state.pop(key, None)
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
        if not active(col, self.today) or (count == 0 and col["hide_empty"] and (col["kind"] == "rules" or read_by_placarrd(col))):
            return "hidden"
        if not col["show_in_tab"] and not (col["rows"]["home"] or col["rows"]["library_pages"]):
            return "hidden"  # a row can't show a hidden collection, so rows keep it visible
        return "visible"

    def _section(self, scope: str, lib: str | None, sec_id) -> dict | None:
        key = (scope, lib)
        if key not in self._sections:
            self._sections[key] = {str(x.get("id")): x for x in self.silo.sections(scope, lib)}
        return self._sections[key].get(str(sec_id)) if sec_id else None

    def _sync_rows(self, col: dict, sid: str, libs: list[str], live: bool) -> None:
        """One row per page asked for: Home and/or each of the collection's library pages."""
        r = col["rows"]
        want = {}
        if r["home"]:
            want["home"] = ("home", None)
        if r["library_pages"]:
            for lib in libs:
                want[f"lib:{lib}"] = ("library", lib)
        entry = self.state.setdefault(col["id"], {}) if not self.dry else {}
        prev = dict((self.state.get(col["id"]) or {}).get("rows") or {})
        if self.dry:
            if want:
                self.say(f"Collection {col['name']}: rows on " + ", ".join("Home" if k == "home" else f"library {k[4:]}" for k in want)
                         + ("" if live else " (switched off for now)"))
            return
        out = {}
        for key, (scope, lib) in want.items():
            body = {"title": r["title"] or col["name"], "enabled": live, "featured": bool(r["hero"] and live),
                    "item_limit": r["size"]}
            found = self._section(scope, lib, prev.get(key))
            if found:
                patch = {k: v for k, v in body.items() if found.get(k) != v}
                if str((found.get("config") or {}).get("library_collection_id") or "") != sid:
                    patch["config"] = {"library_collection_id": sid}
                if patch:
                    self.silo.update_section(str(found["id"]), patch)
                out[key] = str(found["id"])
            else:
                made = self.silo.create_section({**body, "section_type": "collection", "scope": scope,
                                                 **({"library_id": lib} if lib else {}),
                                                 "config": {"library_collection_id": sid}})
                out[key] = str(made["id"])
                self.say(f"Collection {col['name']}: added a row on " + ("Home" if scope == "home" else "its library page"))
        for key, sec_id in prev.items():
            if key not in want:
                self.silo.delete_section(str(sec_id))
        if out:
            entry["rows"] = out
        else:
            entry.pop("rows", None)

    def _sync_rules(self, col: dict, found: dict | None) -> None:
        self._sync_manual(col, found, pick(col, self.rows, self.today))

    def _read(self, col: dict) -> list[dict]:
        got = read_list(col, self.cfg.get("sources") or {})
        if got["error"]:
            self.say(f"Collection {col['name']}: couldn't read the list ({got['error']}), so the last copy is used")
        return got["entries"]

    def _sync_read(self, col: dict, found: dict | None) -> None:
        """A list Placarrd reads: the titles already on Silo, kept in the list's order."""
        members, missing = pick_list(col, self.rows, self._read(col), self.today)
        if not self.dry:
            (self.state.get(col["id"]) or {}).pop("people", None)
        self._sync_manual(col, found, members, missing=missing)

    def _sync_people(self, col: dict, existing: dict[str, list[dict]]) -> None:
        """Seerr, one collection per person: everything they asked for that's on Silo."""
        groups = by_person(self._read(col))
        total = 0
        missing_all = []
        for pid, g in groups.items():
            members, missing = pick_list(col, self.rows, g["entries"], self.today)
            found = existing.get(pid) or []
            for extra in found[1:]:
                self._remove(extra, f"{col['id']}:{pid}", drop_rows=False)
            self._sync_manual(col, found[0] if found else None, members, key=f"{col['id']}:{pid}",
                              title=person_title(col, g["name"]), rows=False, missing=missing)
            total += len(members)
            missing_all += missing
        for pid, cs in existing.items():
            if pid not in groups:  # nothing of theirs on the list any more
                for c in cs:
                    self._remove(c, f"{col['id']}:{pid}")
        self._note(col["id"], count=total, people=len(groups), silo_id=None,
                   missing=len(missing_all), missing_titles=[_brief(e) for e in missing_all[:100]],
                   synced=datetime.now(timezone.utc).isoformat())

    def _sync_manual(self, col: dict, found: dict | None, members: list[dict], key: str | None = None,
                     title: str | None = None, rows: bool = True, missing: list[dict] | None = None) -> None:
        """Keep one manual Silo collection holding exactly these titles, in this order."""
        key, title = key or col["id"], title or col["name"]
        ids = [str(r["content_id"]) for r in members]
        vis = self._visibility(col, len(ids))
        extra = {} if missing is None else {"missing": len(missing), "missing_titles": [_brief(e) for e in missing[:100]]}
        if missing is not None:
            got = missing_titles.handle(self.cfg, col, missing, self.state.get(key) or {}, self.dry, self.say, self.resolver)
            extra.update(placeholders=got["placeholders"], grabbed=got["grabbed"])
        if not found and not ids and col["hide_empty"]:
            self.counts["unchanged"] += 1
            self._note(key, count=0, silo_id=None, **extra)
            self.say(f"Collection {title}: nothing matches yet, so it isn't on Silo")
            return
        libs = self.library_ids_for(col, members, found)
        if self.dry:
            self.say(f"Collection {title}: would hold {len(ids)} titles" + (" (hidden)" if vis == "hidden" else "")
                     + (f", {len(missing)} on the list aren't on Silo" if missing else ""))
            if rows:
                self._sync_rows(col, "", libs, vis == "visible")
            return
        changed = created = False
        if not found:
            try:
                found = self.silo.create_collection({
                    "title": title, "description": col["description"], "collection_type": "manual",
                    "library_ids": libs, "visibility": vis, "slug": marker(key),
                    "management_source": SOURCE, "management_key": key})
            except Exception as e:
                self._name_clash(col, key, title, e)
                raise
            self._note(key, silo_id=str(found["id"]))  # remembered even if the rest fails
            created = True
            current = []
        else:
            patch = {}
            if found.get("title") != title:
                patch["title"] = title
            if (found.get("description") or "") != col["description"]:
                patch["description"] = col["description"]
            if found.get("visibility") != vis:
                patch["visibility"] = vis
            if sorted(map(str, found.get("library_ids") or [])) != sorted(libs):
                patch["library_ids"] = libs
            if not has_marker(found, key):
                patch["slug"] = marker(key)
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
        for pos, item in enumerate(ids):
            if item not in have:
                self.silo.add_member(sid, item, pos)
                have.append(item)
                changed = True
        if ids and have != ids:
            self.silo.order_members(sid, ids)
            changed = True
        if rows:
            self._sync_rows(col, sid, libs, vis == "visible")
        self._sync_poster(col, sid, key, title, created)
        if created:
            self.counts["created"] += 1
            self.say(f"Collection {title}: created on Silo with {len(ids)} title{'' if len(ids) == 1 else 's'}")
        elif changed:
            self.counts["updated"] += 1
            self.say(f"Collection {title}: now {len(ids)} title{'' if len(ids) == 1 else 's'}")
        else:
            self.counts["unchanged"] += 1
        if not ids:  # say why it's empty, rather than leave an empty shelf unexplained
            self.say(f"Collection {title}: no titles on Silo match" + (
                f" ({len(missing)} on the list aren't on Silo yet)" if missing else
                " (check its rules, language and libraries)" if missing is None else ""))
        self._note(key, count=len(ids), silo_id=sid, synced=datetime.now(timezone.utc).isoformat(), **extra)

    def _sync_list(self, col: dict, found: dict | None) -> None:
        sig = _signature(col)
        prev = self.state.get(col["id"]) or {}
        lst = col["list"]
        if lst["provider"] != "tmdb" and not lst["url"]:
            raise ValueError("paste a list link first")
        if found and prev.get("sig") and prev["sig"] not in (sig, _signature(col, legacy=True)):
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
                    "sync_schedule": cron_for(lst["hours"])}
            if col["limit"]:
                body["limit"] = col["limit"]
            if lst["provider"] == "tmdb":
                body.update(preset=lst["preset"], media_type=lst["media_type"])
                if lst["preset"] == "trending":
                    body["time_window"] = lst["time_window"]
            else:
                body["url"] = lst["url"]
            try:
                found = self.silo.import_collection(lst["provider"], body)
            except Exception as e:
                self._name_clash(col, col["id"], col["name"], e)
                raise
            self._note(col["id"], silo_id=str(found.get("id") or ""))
            self.counts["created"] += 1
            self.say(f"Collection {col['name']}: imported by Silo")
            created = True
        else:
            created = False
        vis = self._visibility(col, 1)
        patch = {}
        if found.get("title") != col["name"]:
            patch["title"] = col["name"]
        if found.get("visibility") and found.get("visibility") != vis:
            patch["visibility"] = vis
        if (found.get("description") or "") != col["description"]:
            patch["description"] = col["description"]
        if not has_marker(found, col["id"]):  # Silo's import names the slug after the title
            patch["slug"] = marker(col["id"])
        if found.get("sync_schedule") and found["sync_schedule"] != cron_for(lst["hours"]):
            patch["sync_schedule"] = cron_for(lst["hours"])
        if patch:
            self.silo.update_collection(str(found["id"]), patch)
            self.counts["updated"] += 1
        elif not created:
            self.counts["unchanged"] += 1
        self._sync_rows(col, str(found["id"]), [str(x) for x in found.get("library_ids") or []] or self.library_ids_for(col, [], None), vis == "visible")
        self._sync_poster(col, str(found["id"]), col["id"], col["name"], created)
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
