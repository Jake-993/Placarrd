"""Data sources. Each one turns an outside service into fields on a title.

Titles are matched across services by TMDB, TVDB and IMDb ids. Every source
is optional; overlays that use a source that's switched off simply never match.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests

log = logging.getLogger("placarrd")
TIMEOUT = 15

# --------------------------------------------------------------------------
# catalogue: (key, label, type, kind, sample)
#   type: days_in | days_ago | number | text | list | bool
#   kind: movie | series | both
# --------------------------------------------------------------------------
FIELDS = {
    "silo": [
        ("silo.title", "Title", "text", "both", "Descent"),
        ("silo.year", "Year", "number", "both", 2024),
        ("silo.type", "Type (movie or series)", "text", "both", "series"),
        ("silo.added_ago", "Days since added to Silo", "days_ago", "both", 2),
        ("silo.released_ago", "Days since release (first air date for shows)", "days_ago", "both", 20),
        ("silo.released_in", "Days until release", "days_in", "both", 10),
        ("silo.genres", "Genres", "list", "both", ["Drama"]),
        ("silo.content_rating", "Content rating", "text", "both", "15"),
        ("silo.rating_imdb", "IMDb rating (0-10)", "number", "both", 7.8),
        ("silo.rating_tmdb", "TMDB rating (0-10)", "number", "both", 7.6),
        ("silo.rating_rt_critic", "Rotten Tomatoes critics score", "number", "both", 91),
        ("silo.rating_rt_audience", "Rotten Tomatoes audience score", "number", "both", 85),
        ("silo.studios", "Studios", "list", "movie", ["A24"]),
        ("silo.networks", "Networks", "list", "series", ["Channel 4"]),
        ("silo.language", "Original language (code: en, fr, ja)", "text", "both", "en"),
        ("silo.status", "Show status (continuing, ended)", "text", "series", "continuing"),
        # read from the files (app/quality.py): a movie's best version, or what most of a show's episodes have
        ("silo.resolution", "Resolution (2160, 1080, 720…)", "number", "both", 2160),
        ("silo.quality", "Quality (4K, 1080p, 720p, SD)", "text", "both", "4K"),
        ("silo.hdr", "HDR (Dolby Vision, HDR10+, HDR10, HLG)", "text", "both", "Dolby Vision"),
        ("silo.dolby_vision", "Dolby Vision", "bool", "both", True),
        ("silo.atmos", "Dolby Atmos", "bool", "both", True),
        ("silo.audio", "Audio codec (TrueHD, DTS, DD+…)", "text", "both", "TrueHD"),
        ("silo.channels", "Audio channels (7.1, 5.1, 2.0)", "text", "both", "7.1"),
        ("silo.video_codec", "Video codec (HEVC, H.264, AV1)", "text", "both", "HEVC"),
        ("silo.format", "Quality in one (4K DV Atmos)", "text", "both", "4K DV Atmos"),
        ("silo.versions", "Number of versions (files)", "number", "movie", 1),
    ],
    "sonarr": [
        ("sonarr.premiere_in", "Days until next season premieres", "days_in", "series", 5),
        ("sonarr.premiere_season", "Season number of that premiere", "number", "series", 3),
        ("sonarr.next_episode_in", "Days until the next episode", "days_in", "series", 2),
        ("sonarr.next_episode", "Next episode (S03E04)", "text", "series", "S03E04"),
        ("sonarr.finale_in", "Days until the next finale", "days_in", "series", 2),
        ("sonarr.finale_type", "Next finale type (season, series, midseason)", "text", "series", "season"),
        ("sonarr.finale_season", "Season of the next finale", "number", "series", 2),
        ("sonarr.premiered_ago", "Days since the latest season premiered", "days_ago", "series", 3),
        ("sonarr.premiered_season", "Season number of that premiere", "number", "series", 4),
        ("sonarr.finale_ago", "Days since the last finale aired", "days_ago", "series", 2),
        ("sonarr.aired_finale_type", "Last finale type (season, series, midseason)", "text", "series", "season"),
        ("sonarr.episode_ago", "Days since the latest episode aired", "days_ago", "series", 1),
        ("sonarr.last_episode", "Latest episode (S02E06)", "text", "series", "S02E06"),
        ("sonarr.status", "Status (continuing, ended, upcoming)", "text", "series", "continuing"),
        ("sonarr.language", "Original language", "text", "series", "English"),
        ("sonarr.network", "Network", "text", "series", "Channel 4"),
        ("sonarr.genres", "Genres", "list", "series", ["Drama"]),
        ("sonarr.tags", "Tags", "list", "series", ["favourite"]),
        ("sonarr.monitored", "Monitored", "bool", "series", True),
        ("sonarr.seasons", "Number of seasons", "number", "series", 3),
        ("sonarr.first_aired_ago", "Days since the show first aired", "days_ago", "series", 400),
        ("sonarr.added_ago", "Days since added to Sonarr", "days_ago", "series", 5),
    ],
    "radarr": [
        ("radarr.tags", "Tags", "list", "movie", ["4k"]),
        ("radarr.monitored", "Monitored", "bool", "movie", True),
        ("radarr.downloaded", "Has a file", "bool", "movie", True),
        ("radarr.language", "Original language", "text", "movie", "English"),
        ("radarr.added_ago", "Days since added", "days_ago", "movie", 3),
        ("radarr.digital_in", "Days until digital release", "days_in", "movie", 12),
        ("radarr.digital_ago", "Days since digital release", "days_ago", "movie", 9),
        ("radarr.physical_in", "Days until physical release", "days_in", "movie", 30),
        ("radarr.cinema_ago", "Days since cinema release", "days_ago", "movie", 60),
        ("radarr.release_ago", "Days since home release (digital or physical)", "days_ago", "movie", 12),
        ("radarr.studio", "Studio", "text", "movie", "A24"),
        ("radarr.genres", "Genres", "list", "movie", ["Thriller"]),
        ("radarr.certification", "Certification", "text", "movie", "15"),
        ("radarr.quality", "Quality name", "text", "movie", "Bluray-2160p"),
        ("radarr.resolution", "Resolution (2160, 1080…)", "number", "movie", 2160),
        ("radarr.runtime", "Runtime (minutes)", "number", "movie", 118),
    ],
    "maintainerr": [
        ("maintainerr.delete_in", "Days until Maintainerr deletes it", "days_in", "both", 6),
        ("maintainerr.collection", "Maintainerr collection", "text", "both", "Leaving soon"),
        ("maintainerr.added_ago", "Days since it joined that collection", "days_ago", "both", 24),
    ],
    "tautulli": [
        ("tautulli.viewers", "People who watched (Tautulli)", "number", "both", 4),
        ("tautulli.plays", "Plays (Tautulli)", "number", "both", 11),
        ("tautulli.rank", "Rank among most watched (Tautulli)", "number", "both", 2),
    ],
    "tracearr": [
        ("tracearr.viewers", "People who watched (Tracearr)", "number", "both", 4),
        ("tracearr.plays", "Plays (Tracearr)", "number", "both", 11),
        ("tracearr.rank", "Rank among most watched (Tracearr)", "number", "both", 2),
        ("tracearr.last_watched_ago", "Days since someone last watched", "days_ago", "both", 1),
    ],
    "tmdb": [
        ("tmdb.trending_rank", "TMDB trending position", "number", "both", 7),
        ("tmdb.trending", "On TMDB trending", "bool", "both", True),
    ],
    "placeholders": [
        ("placeholder.active", "Is a coming-soon placeholder", "bool", "both", True),
        ("placeholder.release_in", "Days until it comes out", "days_in", "both", 12),
        ("placeholder.release_label", "How it comes out (On digital, In cinemas, Premieres)", "text", "both", "On digital"),
        ("placeholder.reason", "Why it's a placeholder (Request needed, Not in library)", "text", "both", "Request needed"),
    ],
    "api": [  # labels other programs put on a title through the API (app/labels.py)
        ("api.labels", "Labels set through the API", "list", "both", ["requested"]),
        ("api.text", "Text of the newest label", "text", "both", "Requested by Sam"),
        ("api.expires_in", "Days until a label expires", "days_in", "both", 3),
    ],
}
TYPES = {k: t for group in FIELDS.values() for (k, _, t, _, _) in group}
SAMPLES = {k: s for group in FIELDS.values() for (k, _, _, _, s) in group}

SOURCES = [
    {"key": "sonarr", "name": "Sonarr", "help": "Sonarr → Settings → General → API Key.", "about": "Air dates, premieres, finales and tags for shows.",
     "settings": [("url", "Address", "text", "http://192.168.1.20:8989"), ("api_key", "API key", "secret", ""),
                  ("require_downloaded", "Wait for the download before “new episode” overlays", "bool", True)]},
    {"key": "radarr", "name": "Radarr", "help": "Radarr → Settings → General → API Key.", "about": "Release dates, quality, studio and tags for movies.",
     "settings": [("url", "Address", "text", "http://192.168.1.20:7878"), ("api_key", "API key", "secret", "")]},
    {"key": "maintainerr", "name": "Maintainerr", "help": "Usually just the address. Add a key only if you set one in Maintainerr.", "about": "When titles in deleting collections will be removed.",
     "settings": [("url", "Address", "text", "http://192.168.1.20:6246"), ("api_key", "API key (if set)", "secret", ""),
                  ("deleting_only", "Only collections that delete", "bool", True)]},
    {"key": "tautulli", "name": "Tautulli", "help": "Tautulli → Settings → Web Interface → API key. Doesn't see plays on Silo: use Tracearr for those.", "about": "Watch stats from Tautulli: plays, viewers, most watched.",
     "settings": [("url", "Address", "text", "http://192.168.1.20:8181"), ("api_key", "API key", "secret", ""),
                  ("days", "Look back (days)", "number", 30), ("count", "Titles to rank", "number", 50)]},
    {"key": "tracearr", "name": "Tracearr", "help": "Tracearr → Settings → API → create a public key (starts trr_pub_). Needs Tracearr 2.0 or later.", "about": "Watch stats across every server Tracearr monitors, Silo included.",
     "settings": [("url", "Address", "text", "http://192.168.1.20:3019"), ("api_key", "Public API key (trr_pub_…)", "secret", ""),
                  ("days", "Look back (days)", "number", 30), ("server_id", "Server ID (optional)", "text", "")]},
    {"key": "tmdb", "name": "TMDB", "help": "A free API key or read access token from themoviedb.org → Settings → API.", "about": "What's trending worldwide on TMDB.",
     "settings": [("api_key", "API key or read token", "secret", ""), ("window", "Trending window (day or week)", "text", "week"),
                  ("pages", "Pages to read (20 titles each)", "number", 3),
                  ("base_url", "API address", "text", "https://api.themoviedb.org")]},
    {"key": "trakt", "name": "Trakt", "lists": True,
     "help": "trakt.tv → Settings → Your API Apps → New Application (any name; redirect URI urn:ietf:wg:oauth:2.0:oob) → copy the Client ID.",
     "about": "Trakt charts, lists and watchlists for collections.",
     "settings": [("client_id", "Client ID", "secret", "")]},
    {"key": "simkl", "name": "Simkl", "lists": True,
     "help": "simkl.com → Settings → Developer → Create new app → copy the Client ID.",
     "about": "Simkl's trending charts for collections.",
     "settings": [("client_id", "Client ID", "secret", "")]},
    {"key": "seerr", "name": "Seerr", "lists": True,
     "help": "Seerr (or Overseerr, Jellyseerr) → Settings → General → API Key.",
     "about": "Requests for collections: everyone's, or one collection per person.",
     "settings": [("url", "Address", "text", "http://192.168.1.20:5055"), ("api_key", "API key", "secret", "")]},
    {"key": "placeholders", "name": "Coming soon placeholders",
     "help": "Add a folder for each to docker-compose (for example ./placeholders/movies:/placeholders/movies), "
             "mount the same folders into Silo and add them to your Movies and Shows libraries. Don't add them to Radarr or Sonarr.",
     "about": "Puts monitored Radarr and Sonarr titles that aren't out yet on Silo, with a Coming soon poster. "
              "Each one is removed when the real file arrives.",
     "settings": [("movies", "Movies (from Radarr)", "bool", True), ("shows", "New shows (from Sonarr)", "bool", True),
                  ("movies_dir", "Movies placeholder folder", "text", "/placeholders/movies"),
                  ("tv_dir", "Shows placeholder folder", "text", "/placeholders/tv"),
                  ("days_ahead", "Days ahead", "number", 90),
                  ("include_cinema", "Movies: also count cinema release dates (normally digital only)", "bool", False),
                  ("include_released", "Also titles already out but not downloaded yet", "bool", False),
                  ("trailers", "Use the real trailer when it can be downloaded (YouTube)", "bool", False),
                  ("trailer_quality", "Trailer quality", "choice", "720p"),
                  ("instant_unwatch", "Clear a placeholder's watched mark and resume point as soon as a play ends", "bool", True)],
     "choices": {"trailer_quality": [["360p", "360p (smallest)"], ["480p", "480p"], ["720p", "720p"],
                                     ["1080p", "1080p"], ["best", "Best available (can be 4K)"]]},
     "hints": {"trailer_quality": "The nearest size YouTube has is used when a trailer doesn't come in this one. "
                                  "Trailers already downloaded are swapped for the new size a few at a time."}},
]
KEEP_DEFAULT = {"window", "base_url", "movies_dir", "tv_dir"}  # text settings that start filled in


def default_source_settings() -> dict:
    out = {}
    for s in SOURCES:
        out[s["key"]] = {"enabled": False, **{k: d if t != "text" or k in KEEP_DEFAULT else "" for k, _, t, d in s["settings"]}}
    return out


# --------------------------------------------------------------------------
class Index:
    """Lookup of fields by any provider id."""

    def __init__(self):
        self.by = {}
        self.count = 0

    def add(self, ids: dict, fields: dict, kind: str | None = None):
        self.count += 1
        for k, v in ids.items():
            if v:
                key = (kind or "*", k, str(v))
                self.by.setdefault(key, {}).update(fields)

    def get(self, ids: dict, kind: str) -> dict:
        out = {}
        for k in ("tmdb_id", "tvdb_id", "imdb_id"):
            v = ids.get(k)
            if not v:
                continue
            for kk in ((kind, k, str(v)), ("*", k, str(v))):
                if kk in self.by:
                    for f, val in self.by[kk].items():
                        out.setdefault(f, val)
        return out


def _session(headers: dict | None = None) -> requests.Session:
    s = requests.Session()
    s.headers.update(headers or {})
    return s


def _get(s, url, **params):
    r = s.get(url, params=params, timeout=TIMEOUT)
    if not r.ok:
        raise RuntimeError(f"{url.split('//')[-1].split('/')[0]}: HTTP {r.status_code}")
    return r.json()


def _ts(v):
    if not v:
        return None
    try:
        if isinstance(v, (int, float)):
            return datetime.fromtimestamp(v / (1000 if v > 1e11 else 1), timezone.utc)
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def safe_zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo((name or "UTC").strip())
    except Exception:
        log.warning("Unknown time zone %r, using UTC", name)
        return ZoneInfo("UTC")


class Clock:
    def __init__(self, tz_name: str):
        self.tz = safe_zone(tz_name)
        self.now = datetime.now(timezone.utc)
        self.today = self.now.astimezone(self.tz).date()

    def days(self, when: datetime) -> int:
        return (when.astimezone(self.tz).date() - self.today).days


# ---------------------------------------------------------------- sonarr
def fetch_sonarr(c: dict, clock: Clock, tags_only=False, series_id: int | None = None) -> Index:
    """Every show, or with series_id just that one (for webhooks)."""
    s = _session({"X-Api-Key": c["api_key"]})
    base = c["url"].rstrip("/")
    tags = {t["id"]: t["label"] for t in _get(s, f"{base}/api/v3/tag")}
    start, end = clock.now - timedelta(days=120), clock.now + timedelta(days=400)
    if series_id is not None:
        series = [_get(s, f"{base}/api/v3/series/{int(series_id)}")]
        cal = [e for e in _get(s, f"{base}/api/v3/episode", seriesId=int(series_id))
               if _ts(e.get("airDateUtc")) and start <= _ts(e["airDateUtc"]) <= end]
    else:
        series = _get(s, f"{base}/api/v3/series")
        cal = _get(s, f"{base}/api/v3/calendar", unmonitored="true", includeSeries="false",
                   start=start.strftime("%Y-%m-%dT%H:%M:%SZ"), end=end.strftime("%Y-%m-%dT%H:%M:%SZ"))
    eps = defaultdict(list)
    for e in cal:
        if e.get("seasonNumber", 0) > 0 and _ts(e.get("airDateUtc")):
            e["_air"] = _ts(e["airDateUtc"])
            e["_days"] = clock.days(e["_air"])
            eps[e["seriesId"]].append(e)
    have = (lambda e: e.get("hasFile")) if c.get("require_downloaded", True) else (lambda e: True)
    code = lambda e: f"S{e['seasonNumber']:02d}E{e['episodeNumber']:02d}"
    idx = Index()
    for sr in series:
        f = {"sonarr.status": sr.get("status"), "sonarr.network": sr.get("network"),
             "sonarr.language": (sr.get("originalLanguage") or {}).get("name"),
             "sonarr.genres": sr.get("genres") or [], "sonarr.tags": [tags.get(t, str(t)) for t in sr.get("tags", [])],
             "sonarr.monitored": bool(sr.get("monitored")),
             "sonarr.seasons": len([x for x in sr.get("seasons", []) if x.get("seasonNumber", 0) > 0])}
        for fk, src in (("sonarr.first_aired_ago", "firstAired"), ("sonarr.added_ago", "added")):
            t = _ts(sr.get(src))
            if t and clock.days(t) <= 0:
                f[fk] = -clock.days(t)
        es = eps.get(sr["id"], [])
        future = sorted((e for e in es if e["_air"] > clock.now), key=lambda e: e["_air"])
        past = sorted((e for e in es if e["_air"] <= clock.now), key=lambda e: e["_air"], reverse=True)
        if future:
            f["sonarr.next_episode_in"], f["sonarr.next_episode"] = future[0]["_days"], code(future[0])
            prem = next((e for e in future if e.get("episodeNumber") == 1), None)
            if prem:
                f["sonarr.premiere_in"], f["sonarr.premiere_season"] = prem["_days"], prem["seasonNumber"]
            fin = next((e for e in future if e.get("finaleType")), None)
            if fin:
                f["sonarr.finale_in"], f["sonarr.finale_type"], f["sonarr.finale_season"] = fin["_days"], fin["finaleType"], fin["seasonNumber"]
        got = [e for e in past if have(e)]
        if got:
            f["sonarr.episode_ago"], f["sonarr.last_episode"] = -got[0]["_days"], code(got[0])
            prem = next((e for e in got if e.get("episodeNumber") == 1), None)
            if prem:
                f["sonarr.premiered_ago"], f["sonarr.premiered_season"] = -prem["_days"], prem["seasonNumber"]
            fin = next((e for e in got if e.get("finaleType")), None)
            if fin:
                f["sonarr.finale_ago"], f["sonarr.aired_finale_type"] = -fin["_days"], fin["finaleType"]
        idx.add({"tvdb_id": sr.get("tvdbId"), "tmdb_id": sr.get("tmdbId"), "imdb_id": sr.get("imdbId")}, f, "series")
    return idx


# ---------------------------------------------------------------- radarr
def fetch_radarr(c: dict, clock: Clock, movie_id: int | None = None) -> Index:
    """Every movie, or with movie_id just that one (for webhooks)."""
    s = _session({"X-Api-Key": c["api_key"]})
    base = c["url"].rstrip("/")
    tags = {t["id"]: t["label"] for t in _get(s, f"{base}/api/v3/tag")}
    idx = Index()
    movies = [_get(s, f"{base}/api/v3/movie/{int(movie_id)}")] if movie_id is not None else _get(s, f"{base}/api/v3/movie")
    for m in movies:
        f = {"radarr.tags": [tags.get(t, str(t)) for t in m.get("tags", [])],
             "radarr.monitored": bool(m.get("monitored")), "radarr.downloaded": bool(m.get("hasFile")),
             "radarr.studio": m.get("studio"), "radarr.genres": m.get("genres") or [],
             "radarr.certification": m.get("certification"), "radarr.runtime": m.get("runtime"),
             "radarr.language": (m.get("originalLanguage") or {}).get("name")}
        for key, src in (("added", "added"), ("digital", "digitalRelease"), ("physical", "physicalRelease"), ("cinema", "inCinemas")):
            t = _ts(m.get(src))
            if not t:
                continue
            d = clock.days(t)
            if d > 0 and key in ("digital", "physical"):
                f[f"radarr.{key}_in"] = d
            elif d <= 0 and key in ("added", "digital", "cinema"):
                f[f"radarr.{key}_ago"] = -d
        homes = [_ts(m.get(k)) for k in ("digitalRelease", "physicalRelease")]
        homes = [clock.days(t) for t in homes if t and clock.days(t) <= 0]
        if homes:
            f["radarr.release_ago"] = -max(homes)
        mf = m.get("movieFile") or {}
        q = ((mf.get("quality") or {}).get("quality") or {})
        if q:
            f["radarr.quality"], f["radarr.resolution"] = q.get("name"), q.get("resolution")
        idx.add({"tmdb_id": m.get("tmdbId"), "imdb_id": m.get("imdbId")}, f, "movie")
    return idx


# ---------------------------------------------------------------- maintainerr
# Maintainerr actions that never delete: unmonitor (3), do nothing (4), change quality profile (7).
NON_DELETING_ACTIONS = {3, 4, 7}


def fetch_maintainerr(c: dict, clock: Clock) -> Index:
    s = _session({"X-Api-Key": c["api_key"]} if c.get("api_key") else {})
    base = c["url"].rstrip("/")
    idx = Index()
    for col in _get(s, f"{base}/api/collections"):
        days = col.get("deleteAfterDays")
        if not col.get("isActive", True) or not days:
            continue
        if c.get("deleting_only", True) and col.get("arrAction") in NON_DELETING_ACTIONS:
            continue
        kind = "movie" if str(col.get("type")).lower() in ("1", "movie") else "series"
        media = col.get("media")
        if media is None:
            media, page = [], 1
            while page < 100:
                data = _get(s, f"{base}/api/collections/media/{col['id']}/content/{page}", size=100)
                items = data.get("items", data if isinstance(data, list) else [])
                media += items
                if len(items) < 100:
                    break
                page += 1
        for m in media:
            added = _ts(m.get("addDate"))
            if not added:
                continue
            delete_in = clock.days(added + timedelta(days=int(days)))
            f = {"maintainerr.delete_in": max(delete_in, 0), "maintainerr.collection": col.get("title"),
                 "maintainerr.added_ago": -clock.days(added)}
            ids = {"tmdb_id": m.get("tmdbId"), "tvdb_id": m.get("tvdbId"), "imdb_id": m.get("imdbId")}
            # keep the earliest deletion if a title is in several collections
            existing = idx.get(ids, kind)
            if existing.get("maintainerr.delete_in", 1e9) <= f["maintainerr.delete_in"]:
                continue
            idx.add(ids, f, kind)
    return idx


# ---------------------------------------------------------------- tautulli
def _guid_ids(guids) -> dict:
    out = {}
    for g in guids or []:
        g = g.get("id") if isinstance(g, dict) else g
        for pfx, key in (("tmdb://", "tmdb_id"), ("tvdb://", "tvdb_id"), ("imdb://", "imdb_id")):
            if str(g).startswith(pfx):
                out[key] = str(g)[len(pfx):]
    return out


def fetch_tautulli(c: dict, clock: Clock) -> Index:
    s = _session()
    base = c["url"].rstrip("/") + "/api/v2"
    call = lambda cmd, **p: _get(s, base, apikey=c["api_key"], cmd=cmd, **p)["response"]["data"]
    idx = Index()
    for stat, kind in (("popular_movies", "movie"), ("popular_tv", "series")):
        data = call("get_home_stats", stat_id=stat, time_range=int(c.get("days") or 30), stats_count=int(c.get("count") or 50))
        rows = data.get("rows", []) if isinstance(data, dict) else (data[0].get("rows", []) if data else [])
        misses = 0
        for rank, row in enumerate(rows, 1):
            key = row.get("grandparent_rating_key") or row.get("rating_key")
            try:
                meta = call("get_metadata", rating_key=key)
                misses = 0
            except Exception:
                misses += 1
                if misses >= 5:  # Tautulli is struggling: keep what we have rather than wait on every title
                    break
                continue
            ids = _guid_ids(meta.get("guids"))
            idx.add(ids, {"tautulli.viewers": row.get("users_watched"), "tautulli.plays": row.get("total_plays"),
                          "tautulli.rank": rank}, kind)
    return idx


# ---------------------------------------------------------------- tracearr
def _find_ids(obj, prefer=("show", "grandparent", "series", "parent")) -> tuple[dict, str | None]:
    """Pull provider ids out of a history row whatever its exact shape."""
    def ids_of(d):
        out = {}
        for k, std in (("tmdb", "tmdb_id"), ("tvdb", "tvdb_id"), ("imdb", "imdb_id")):
            for cand in (f"{k}_id", f"{k}Id", k):
                v = d.get(cand)
                if v and not isinstance(v, (dict, list)):
                    out[std] = str(v)
                    break
        ext = d.get("external_ids") or d.get("externalIds") or d.get("ids") or {}
        if isinstance(ext, dict):
            for k, std in (("tmdb", "tmdb_id"), ("tvdb", "tvdb_id"), ("imdb", "imdb_id")):
                if ext.get(k) and std not in out:
                    out[std] = str(ext[k])
        return out

    mtype = str(obj.get("media_type") or obj.get("mediaType") or (obj.get("media") or {}).get("type") or "").lower()
    if mtype == "episode":
        for p in prefer:
            for k in (p, f"{p}_media", f"{p}Media"):
                if isinstance(obj.get(k), dict):
                    got = ids_of(obj[k])
                    if got:
                        return got, "series"
            got = {std: obj.get(f"{p}_{k}_id") or obj.get(f"{p}{k.capitalize()}Id")
                   for k, std in (("tmdb", "tmdb_id"), ("tvdb", "tvdb_id"), ("imdb", "imdb_id"))}
            got = {k: str(v) for k, v in got.items() if v}
            if got:
                return got, "series"
        return {}, "episode"
    media = obj.get("media") if isinstance(obj.get("media"), dict) else obj
    return ids_of(media) or ids_of(obj), "movie" if mtype == "movie" else None


def fetch_tracearr(c: dict, clock: Clock) -> Index:
    s = _session({"Authorization": f"Bearer {c['api_key']}"})
    base = c["url"].rstrip("/") + "/api/v2/public"
    since = (clock.now - timedelta(days=int(c.get("days") or 30))).strftime("%Y-%m-%dT%H:%M:%SZ")
    stats: dict = defaultdict(lambda: {"plays": 0, "users": set(), "last": None, "kind": None})
    show_cache: dict = {}
    cursor, pages = None, 0
    while pages < 300:
        params = {"since": since, "pageSize": 100}
        if cursor:
            params["cursor"] = cursor
        if c.get("server_id"):
            params["server_id"] = c["server_id"]
        data = _get(s, f"{base}/history", **params)
        rows = data.get("data") or data.get("items") or data.get("history") or []
        for row in rows:
            ids, kind = _find_ids(row)
            if kind == "episode":
                sid = row.get("show_media_id") or row.get("showMediaId") or (row.get("show") or {}).get("id")
                if sid:
                    if sid not in show_cache:
                        try:
                            show_cache[sid] = _find_ids(_get(s, f"{base}/media/{sid}"))[0]
                        except Exception:
                            show_cache[sid] = {}
                    ids, kind = show_cache[sid], "series"
            if not ids:
                continue
            key = tuple(sorted(ids.items()))
            st = stats[key]
            st["plays"] += 1
            st["kind"] = kind
            user = row.get("user_id") or row.get("userId") or (row.get("user") or {}).get("id")
            if user:
                st["users"].add(user)
            t = _ts(row.get("started_at") or row.get("startedAt") or row.get("watched_at") or row.get("stopped_at"))
            if t and (not st["last"] or t > st["last"]):
                st["last"] = t
        meta = data.get("meta") or {}
        cursor = meta.get("nextCursor") or meta.get("next_cursor") or data.get("nextCursor")
        pages += 1
        if not cursor or not rows:
            break
    idx = Index()
    ranked = sorted(stats.items(), key=lambda kv: (len(kv[1]["users"]), kv[1]["plays"]), reverse=True)
    for rank, (key, st) in enumerate(ranked, 1):
        f = {"tracearr.viewers": len(st["users"]) or None, "tracearr.plays": st["plays"], "tracearr.rank": rank}
        if st["last"]:
            f["tracearr.last_watched_ago"] = -clock.days(st["last"])
        idx.add(dict(key), f, st["kind"] if st["kind"] in ("movie", "series") else None)
    return idx


# ---------------------------------------------------------------- tmdb
def fetch_tmdb(c: dict, clock: Clock) -> Index:
    key = c.get("api_key", "")
    s = _session({"Authorization": f"Bearer {key}"} if len(key) > 40 else {})
    base = (c.get("base_url") or "https://api.themoviedb.org").rstrip("/")
    window = c.get("window") if c.get("window") in ("day", "week") else "week"
    idx = Index()
    for media, kind in (("movie", "movie"), ("tv", "series")):
        rank, seen = 0, set()
        for page in range(1, min(int(c.get("pages") or 3), 25) + 1):
            params = {"page": page}
            if len(key) <= 40:
                params["api_key"] = key
            data = _get(s, f"{base}/3/trending/{media}/{window}", **params)
            results = data.get("results") or []
            for r in results:
                if not r.get("id") or r["id"] in seen:  # lists can shift between page requests
                    continue
                seen.add(r["id"])
                rank += 1
                idx.add({"tmdb_id": r["id"]}, {"tmdb.trending_rank": rank, "tmdb.trending": True}, kind)
            if not results or page >= int(data.get("total_pages") or 1000):
                break
    return idx


def fetch_placeholders(c: dict, clock: Clock) -> Index:
    from . import placeholders
    return placeholders.fetch(c, clock)


FETCHERS = {"sonarr": fetch_sonarr, "radarr": fetch_radarr, "maintainerr": fetch_maintainerr,
            "tautulli": fetch_tautulli, "tracearr": fetch_tracearr, "tmdb": fetch_tmdb,
            "placeholders": fetch_placeholders}


def _fetch_one(key: str, c: dict, clock: Clock):
    try:
        return FETCHERS[key](c, clock), None
    except Exception as e:
        from .engine import short_error
        log.warning("%s: %s", key, e)
        return None, short_error(e)


def gather(settings: dict, tz: str) -> tuple[dict, dict]:
    """Fetch every enabled source, all at once: the wait is the slowest one, not the sum.
    Returns ({source: Index}, {source: error})."""
    from concurrent.futures import ThreadPoolExecutor
    clock = Clock(tz)
    keys = [k for k in FETCHERS if (settings.get(k) or {}).get("enabled")]
    if not keys:
        return {}, {}
    with ThreadPoolExecutor(max_workers=len(keys)) as ex:
        got = dict(zip(keys, ex.map(lambda k: _fetch_one(k, settings[k], clock), keys)))
    return ({k: idx for k, (idx, err) in got.items() if err is None},
            {k: err for k, (idx, err) in got.items() if err is not None})


def test_source(key: str, c: dict, tz: str) -> dict:
    if key not in FETCHERS:  # a list source (Trakt, Simkl, Seerr)
        from . import lists
        return lists.test(key, c)
    try:
        idx = FETCHERS[key]({**c, "enabled": True}, Clock(tz))
        return {"ok": True, "detail": f"Connected · {idx.count} titles with data"}
    except Exception as e:
        from .engine import short_error
        return {"ok": False, "detail": short_error(e)}
