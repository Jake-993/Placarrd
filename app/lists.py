"""Lists Placarrd reads itself, with the user's own keys from Settings.

Each reader returns the list's titles in order, as entries:
  {"kind": "movie" | "series" | None, "tmdb_id", "tvdb_id", "imdb_id", "title", "year"}
Seerr entries also carry "user": {"id", "name"} (who asked for it).

Collections match these entries to titles already on Silo (by any id, then by
title and year) and keep a manual Silo collection in the list's order. Titles
that aren't on Silo are kept as "missing" for later use.
"""
from __future__ import annotations

import html
import json
import re

import requests

TIMEOUT = 20
BROWSER_UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/124.0 Safari/537.36")

# what each provider offers. "list" means the user pastes a link.
PROVIDERS = {
    "trakt": {"name": "Trakt", "needs": "trakt", "presets": {
        "trending": "Trending now", "popular": "Most popular", "anticipated": "Most anticipated",
        "watched": "Most watched this week", "boxoffice": "Box office (movies)", "list": "A Trakt list or watchlist"}},
    "simkl": {"name": "Simkl", "needs": "simkl", "presets": {
        "today": "Trending today", "week": "Trending this week", "month": "Trending this month"}},
    "seerr": {"name": "Seerr", "needs": "seerr", "presets": {
        "everyone": "Everyone's requests", "per_user": "A collection for each person"}},
    "imdb": {"name": "IMDb", "needs": None, "presets": {
        "top": "Top 250 movies", "toptv": "Top 250 shows", "moviemeter": "Most popular movies",
        "tvmeter": "Most popular shows", "boxoffice": "Box office", "list": "An IMDb list or watchlist"}},
    "letterboxd": {"name": "Letterboxd", "needs": None, "presets": {"list": "A Letterboxd list or watchlist"}},
}
SEERR_STATUS = {"all": "Every request", "pending": "Waiting for approval", "approved": "Approved",
                "processing": "Downloading", "available": "Available"}


class ListError(RuntimeError):
    pass


def _session(headers: dict | None = None) -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": "Placarrd", **(headers or {})})
    return s


def _get(s, url, raw=False, **params):
    try:
        r = s.get(url, params=params or None, timeout=TIMEOUT)
    except requests.RequestException as e:
        raise ListError(f"{_host(url)}: {e.__class__.__name__}") from e
    if r.status_code in (401, 403):
        raise ListError(f"{_host(url)} refused the request (HTTP {r.status_code}). Check the key in Settings."
                        if not raw else f"{_host(url)} blocked the request (HTTP {r.status_code}).")
    if r.status_code == 404:
        raise ListError(f"{_host(url)}: not found. Is the list public?")
    if not r.ok:
        raise ListError(f"{_host(url)}: HTTP {r.status_code}")
    return r if raw else r.json()


def _host(url: str) -> str:
    return url.split("//")[-1].split("/")[0]


def _int(v):
    try:
        return int(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def entry(kind=None, tmdb=None, tvdb=None, imdb=None, title=None, year=None, language=None, genres=None, **extra) -> dict:
    """language: the original language as the list gives it (a code or a name), when it does.
    genres: the list's genres for the title, when it gives them."""
    from .languages import code
    out = {"kind": kind, "tmdb_id": _int(tmdb), "tvdb_id": _int(tvdb),
           "imdb_id": str(imdb) if imdb and str(imdb).startswith("tt") else None,
           "title": str(title or "").strip(), "year": _int(year), "language": code(language), **extra}
    if isinstance(genres, list) and genres:
        out["genres"] = [str(g) for g in genres if g]
    return out


def interleave(*lists):
    """Merge ranked lists of movies and shows into one ranking: 1st movie, 1st show, 2nd movie…"""
    out = []
    for i in range(max((len(x) for x in lists), default=0)):
        for x in lists:
            if i < len(x):
                out.append(x[i])
    return out


# ---------------------------------------------------------------- Trakt
TRAKT_URL = re.compile(r"trakt\.tv/(?:users/([^/?#]+)/(?:lists/([^/?#]+)|(watchlist))|lists/(?:official/)?([^/?#]+))")


def read_trakt(lst: dict, conf: dict, want: int) -> list[dict]:
    key = (conf.get("client_id") or "").strip()
    if not key:
        raise ListError("add your Trakt client ID in Settings first")
    base = (conf.get("base_url") or "https://api.trakt.tv").rstrip("/")
    s = _session({"trakt-api-version": "2", "trakt-api-key": key, "Content-Type": "application/json"})

    def item(x):
        if not isinstance(x, dict):
            return None
        for k, kind in (("movie", "movie"), ("show", "series")):
            if isinstance(x.get(k), dict):
                m = x[k]
                ids = m.get("ids") or {}
                return entry(kind, ids.get("tmdb"), ids.get("tvdb"), ids.get("imdb"), m.get("title"), m.get("year"), m.get("language"), m.get("genres"))
        if "ids" in x:  # /movies/popular returns bare movies
            ids = x["ids"]
            return entry(None, ids.get("tmdb"), ids.get("tvdb"), ids.get("imdb"), x.get("title"), x.get("year"), x.get("language"), x.get("genres"))
        return None

    def pages(path, kind=None, cap=want):
        out, page = [], 1
        while len(out) < cap and page <= 20:
            r = _get(s, f"{base}{path}", raw=True, page=page, limit=100, extended="full")  # full: with the language
            data = r.json() or []
            for x in data:
                e = item(x)
                if e:
                    if kind and not e["kind"]:
                        e["kind"] = kind
                    out.append(e)
            if len(data) < 100 or page >= (_int(r.headers.get("X-Pagination-Page-Count")) or 10**6):
                break
            page += 1
        return out[:cap]

    preset = lst.get("preset")
    if preset == "list":
        m = TRAKT_URL.search(lst.get("url") or "")
        if not m:
            raise ListError("paste a Trakt list link, like https://trakt.tv/users/name/lists/list-name")
        user, slug, watch, lid = m.groups()
        path = (f"/users/{user}/watchlist" if watch else f"/users/{user}/lists/{slug}/items" if slug else f"/lists/{lid}/items")
        out = pages(path, cap=max(want, 1000))
        media = lst.get("media_type")
        return [e for e in out if media in (None, "all") or e["kind"] == ("movie" if media == "movie" else "series")]
    if preset == "boxoffice":
        return [item(x) for x in _get(s, f"{base}/movies/boxoffice", extended="full") if item(x)]
    path = {"trending": "trending", "popular": "popular", "anticipated": "anticipated", "watched": "watched/weekly"}.get(preset, "trending")
    media = lst.get("media_type") or "all"
    movies = pages(f"/movies/{path}", "movie") if media in ("all", "movie") else []
    shows = pages(f"/shows/{path}", "series") if media in ("all", "tv") else []
    return interleave(movies, shows)


# ---------------------------------------------------------------- Simkl
def _simkl_ids(x: dict) -> dict:
    ids = x.get("ids") or {}
    return {"tmdb": ids.get("tmdb") or x.get("tmdb"), "tvdb": ids.get("tvdb"), "imdb": ids.get("imdb") or x.get("imdb")}


def read_simkl(lst: dict, conf: dict, want: int) -> list[dict]:
    key = (conf.get("client_id") or "").strip()
    if not key:
        raise ListError("add your Simkl client ID in Settings first")
    base = (conf.get("data_url") or "https://data.simkl.in").rstrip("/")
    s = _session()
    window = lst.get("preset") if lst.get("preset") in ("today", "week", "month") else "today"
    params = {"client_id": key, "app-name": "placarrd", "app-version": "1"}

    def chart(kind, simkl_type):
        last = None
        for path in (f"/discover/trending/{simkl_type}/{window}_100.json", f"/trending/{simkl_type}_{window}.json"):
            try:
                data = _get(s, base + path, **params)
            except ListError as e:
                last = e
                continue
            if isinstance(data, dict):
                data = data.get("items") or data.get("results") or []
            out = []
            for x in data if isinstance(data, list) else []:
                if isinstance(x, dict):
                    out.append(entry(kind, title=x.get("title"), year=x.get("year") or str(x.get("release_date") or "")[:4],
                                     language=x.get("language") or x.get("original_language"), genres=x.get("genres"), **_simkl_ids(x)))
            return out
        raise last or ListError("Simkl: no trending data")

    media = lst.get("media_type") or "all"
    movies = chart("movie", "movies") if media in ("all", "movie") else []
    shows = chart("series", "tv") if media in ("all", "tv") else []
    return interleave(movies, shows)[:max(want, 100)]


# ---------------------------------------------------------------- Seerr (Overseerr / Jellyseerr)
def seerr_user(u: dict) -> dict:
    u = u or {}
    name = u.get("displayName") or u.get("username") \
        or str(u.get("email") or "").split("@")[0] or f"User {u.get('id')}"
    return {"id": str(u.get("id") or name), "name": name}


def read_seerr(lst: dict, conf: dict, want: int) -> list[dict]:
    url, key = (conf.get("url") or "").rstrip("/"), (conf.get("api_key") or "").strip()
    if not url or not key:
        raise ListError("add Seerr's address and API key in Settings first")
    s = _session({"X-Api-Key": key})
    status = lst.get("status") if lst.get("status") in SEERR_STATUS else "all"
    media = {"movie": "movie", "tv": "tv"}.get(lst.get("media_type"), "all")
    out, skip = [], 0
    while skip < 5000:
        data = _get(s, f"{url}/api/v1/request", take=100, skip=skip, filter=status, sort="added", mediaType=media)
        results = data.get("results") or []
        for r in results:
            if r.get("status") == 3:  # declined
                continue
            m = r.get("media") or {}
            kind = "series" if (r.get("type") or m.get("mediaType")) == "tv" else "movie"
            out.append(entry(kind, m.get("tmdbId"), m.get("tvdbId"), m.get("imdbId"),
                             user=seerr_user(r.get("requestedBy")), requested=r.get("createdAt")))
        pages = (data.get("pageInfo") or {}).get("pages") or 1
        skip += 100
        if not results or skip >= pages * 100:
            break
    return out


def test_seerr(conf: dict) -> str:
    url, key = (conf.get("url") or "").rstrip("/"), (conf.get("api_key") or "").strip()
    if not url or not key:
        raise ListError("Add the address and API key first")
    data = _get(_session({"X-Api-Key": key}), f"{url}/api/v1/request/count")
    return f"Connected · {data.get('total', 0)} requests"


# ---------------------------------------------------------------- IMDb
IMDB_CHARTS = {"top": "/chart/top/", "toptv": "/chart/toptv/", "moviemeter": "/chart/moviemeter/",
               "tvmeter": "/chart/tvmeter/", "boxoffice": "/chart/boxoffice/"}
IMDB_TV = {"tvSeries", "tvMiniSeries", "tvShort", "tvSpecial"}
IMDB_URL = re.compile(r"imdb\.com/(?:list/(ls\d+)|user/(ur\d+)/watchlist)")


def _next_data(text: str):
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except ValueError:
        return None


def _imdb_nodes(data) -> list[dict]:
    """Every title node in a __NEXT_DATA__ blob, in page order (id tt…, titleText, releaseYear, titleType)."""
    out, seen = [], set()

    def walk(x):
        if isinstance(x, dict):
            tid = x.get("id")
            if isinstance(tid, str) and re.fullmatch(r"tt\d+", tid) and ("titleText" in x or "titleType" in x):
                if tid not in seen:
                    seen.add(tid)
                    out.append(x)
                return
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(data)
    return out


def parse_imdb(text: str, kind_hint=None) -> list[dict]:
    data = _next_data(text)
    out = []
    if data:
        for n in _imdb_nodes(data):
            t = (n.get("titleType") or {}).get("id")
            kind = "series" if t in IMDB_TV else "movie" if t else kind_hint
            out.append(entry(kind, imdb=n["id"], title=(n.get("titleText") or {}).get("text"),
                             year=(n.get("releaseYear") or {}).get("year")))
    if not out:  # older pages: title links in order
        seen = set()
        for tid in re.findall(r"/title/(tt\d+)", text):
            if tid not in seen:
                seen.add(tid)
                out.append(entry(kind_hint, imdb=tid))
    return out


def read_imdb(lst: dict, conf: dict, want: int) -> list[dict]:
    base = (conf.get("base_url") or "https://www.imdb.com").rstrip("/")
    s = _session({"User-Agent": BROWSER_UA, "Accept-Language": "en-US,en;q=0.9"})
    preset = lst.get("preset")
    if preset in IMDB_CHARTS:
        hint = "series" if preset in ("toptv", "tvmeter") else "movie"
        return parse_imdb(_get(s, base + IMDB_CHARTS[preset], raw=True).text, hint)
    m = IMDB_URL.search(lst.get("url") or "")
    if not m:
        raise ListError("paste an IMDb list link, like https://www.imdb.com/list/ls012345678/")
    path = f"/list/{m.group(1)}/" if m.group(1) else f"/user/{m.group(2)}/watchlist/"
    out, seen = [], set()
    for page in range(1, 21):
        got = parse_imdb(_get(s, base + path, raw=True, **({"page": page} if page > 1 else {})).text)
        new = [e for e in got if e["imdb_id"] not in seen]
        if not new:
            break
        seen.update(e["imdb_id"] for e in new)
        out.extend(new)
        if len(out) >= max(want, 1000):
            break
    return out


# ---------------------------------------------------------------- Letterboxd
LB_URL = re.compile(r"letterboxd\.com/([^/?#]+)/(?:list/([^/?#]+)|(watchlist))")
LB_ITEM = re.compile(r"<(?:li|div)[^>]*?(data-film-id=\"[^\"]*\"[^>]*)>", re.S)


def parse_letterboxd(text: str) -> list[dict]:
    out = []
    for attrs in LB_ITEM.findall(text):
        a = dict(re.findall(r'data-([\w-]+)="([^"]*)"', attrs))
        name = html.unescape(a.get("item-full-display-name") or a.get("item-name") or a.get("film-name") or "")
        year = a.get("film-release-year")
        m = re.search(r"\s*\((\d{4})\)$", name)
        if m:
            name, year = name[:m.start()], year or m.group(1)
        if not name:
            continue
        out.append(entry("movie", tmdb=a.get("tmdb-id"), title=name, year=year,
                         slug=(a.get("target-link") or a.get("film-slug") or "").strip("/").split("/")[-1]))
    return out


def read_letterboxd(lst: dict, conf: dict, want: int) -> list[dict]:
    m = LB_URL.search(lst.get("url") or "")
    if not m:
        raise ListError("paste a Letterboxd list link, like https://letterboxd.com/name/list/list-name/")
    user, slug, watch = m.groups()
    base = (conf.get("base_url") or "https://letterboxd.com").rstrip("/")
    path = f"/{user}/watchlist/" if watch else f"/{user}/list/{slug}/"
    s = _session({"User-Agent": BROWSER_UA, "Accept-Language": "en-US,en;q=0.9"})
    out, seen = [], set()
    for page in range(1, 21):
        got = parse_letterboxd(_get(s, base + path + (f"page/{page}/" if page > 1 else ""), raw=True).text)
        new = [e for e in got if (e["title"], e["year"]) not in seen]
        if not new:
            break
        seen.update((e["title"], e["year"]) for e in new)
        out.extend(new)
        if len(out) >= max(want, 1000):
            break
    return out


READERS = {"trakt": read_trakt, "simkl": read_simkl, "seerr": read_seerr, "imdb": read_imdb, "letterboxd": read_letterboxd}


def read(lst: dict, sources: dict, want: int = 100) -> list[dict]:
    """Read a list. sources is cfg["sources"] (keys live there)."""
    provider = lst.get("provider")
    if provider not in READERS:
        raise ListError(f"unknown list source {provider}")
    needs = PROVIDERS[provider]["needs"]
    conf = (sources or {}).get(needs or provider) or {}
    if needs and not conf.get("enabled"):
        raise ListError(f"turn on {PROVIDERS[provider]['name']} in Settings first")
    return READERS[provider](lst, conf, want)


def test(key: str, conf: dict) -> dict:
    """Settings → Save and test for the list sources."""
    try:
        if key == "seerr":
            return {"ok": True, "detail": test_seerr(conf)}
        if key == "trakt":
            n = len(read_trakt({"preset": "trending", "media_type": "movie"}, conf, 10))
        else:
            n = len(read_simkl({"preset": "today", "media_type": "movie"}, conf, 10))
        return {"ok": True, "detail": f"Connected · read {n} trending movies"}
    except Exception as e:
        return {"ok": False, "detail": str(e)}


# ---------------------------------------------------------------- matching to Silo
def _norm(title) -> str:
    return re.sub(r"[^a-z0-9]+", "", html.unescape(str(title or "")).lower().replace("&", "and"))


class Matcher:
    """Finds a list entry among the titles on Silo: by any id, else by title and year."""

    def __init__(self, rows: list[dict]):
        self.by_id, self.by_title = {}, {}
        # a real title wins over a placeholder for the same one (the file has just arrived)
        for r in sorted(rows, key=lambda r: bool((r.get("fields") or {}).get("placeholder.active"))):
            for k, v in (r.get("ids") or {}).items():
                if v:
                    self.by_id.setdefault((k, str(v)), []).append(r)
            t = _norm(r.get("title"))
            if t:
                self.by_title.setdefault(t, []).append(r)

    def find(self, e: dict) -> dict | None:
        def fits(r):
            return not e.get("kind") or r.get("kind") == e["kind"]
        for k in ("tmdb_id", "tvdb_id", "imdb_id"):
            if e.get(k):
                for r in self.by_id.get((k, str(e[k])), []):
                    if fits(r):
                        return r
        t = _norm(e.get("title"))
        if t:
            for r in self.by_title.get(t, []):
                if fits(r) and (not e.get("year") or not r.get("year") or abs(int(r["year"]) - int(e["year"])) <= 1):
                    return r
        return None
