"""Source parsers against messy and alternative response shapes (no network)."""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import sources  # noqa: E402
from app.sources import Clock  # noqa: E402

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def iso(days, hour=12):
    return (NOW + timedelta(days=days)).replace(hour=hour).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def clock():
    c = Clock("Europe/London")
    c.now, c.today = NOW, NOW.date()
    return c


def fake(monkeypatch, routes):
    """routes: list of (url substring, response or callable(params))."""
    calls = []

    def _get(s, url, **params):
        calls.append((url, params))
        for frag, resp in routes:
            if frag in url:
                return resp(params) if callable(resp) else resp
        raise RuntimeError(f"HTTP 404 {url}")
    monkeypatch.setattr(sources, "_get", _get)
    return calls


# ------------------------------------------------------------------ sonarr
def test_sonarr(monkeypatch, clock):
    fake(monkeypatch, [
        ("/tag", [{"id": 1, "label": "4k"}]),
        ("/series", [
            {"id": 1, "tvdbId": 11, "tmdbId": 0, "status": "continuing", "tags": [1, 99], "seasons": [{"seasonNumber": 0}, {"seasonNumber": 1}, {"seasonNumber": 2}],
             "firstAired": iso(-800), "added": iso(-30)},
            {"id": 2, "tvdbId": 22, "status": "ended", "seasons": []},   # no episodes at all
            {"id": 3, "imdbId": "tt3", "status": "upcoming"},             # only an imdb id, no seasons key
        ]),
        ("/calendar", [
            {"seriesId": 1, "seasonNumber": 0, "episodeNumber": 1, "airDateUtc": iso(1), "hasFile": False},  # special: ignored
            {"seriesId": 1, "seasonNumber": 2, "episodeNumber": 1, "airDateUtc": iso(-3), "hasFile": True},
            {"seriesId": 1, "seasonNumber": 2, "episodeNumber": 2, "airDateUtc": iso(4), "hasFile": False},
            {"seriesId": 1, "seasonNumber": 2, "episodeNumber": 8, "airDateUtc": iso(30), "finaleType": "season"},
            {"seriesId": 1, "seasonNumber": 3, "episodeNumber": 1, "airDateUtc": None},  # no date: ignored
            {"seriesId": 3, "seasonNumber": 1, "episodeNumber": 1, "airDateUtc": iso(10)},
            {"seriesId": 99, "seasonNumber": 1, "episodeNumber": 1, "airDateUtc": iso(1)},  # unknown series
        ]),
    ])
    idx = sources.fetch_sonarr({"url": "http://s", "api_key": "k", "require_downloaded": True}, clock)
    a = idx.get({"tvdb_id": "11"}, "series")
    assert a["sonarr.premiered_ago"] == 3 and a["sonarr.premiered_season"] == 2
    assert a["sonarr.next_episode_in"] == 4 and a["sonarr.next_episode"] == "S02E02"
    assert a["sonarr.finale_in"] == 30 and a["sonarr.finale_type"] == "season"
    assert "sonarr.premiere_in" not in a
    assert a["sonarr.tags"] == ["4k", "99"] and a["sonarr.seasons"] == 2
    assert a["sonarr.first_aired_ago"] == 800 and a["sonarr.added_ago"] == 30
    b = idx.get({"tvdb_id": "22"}, "series")
    assert b["sonarr.status"] == "ended" and "sonarr.episode_ago" not in b
    c = idx.get({"imdb_id": "tt3"}, "series")
    assert c["sonarr.premiere_in"] == 10 and c["sonarr.premiere_season"] == 1
    assert idx.get({"tvdb_id": "11"}, "movie") == {}  # kinds don't leak


def test_sonarr_require_downloaded_off(monkeypatch, clock):
    fake(monkeypatch, [("/tag", []), ("/series", [{"id": 1, "tvdbId": 5}]),
                       ("/calendar", [{"seriesId": 1, "seasonNumber": 1, "episodeNumber": 3, "airDateUtc": iso(-2), "hasFile": False}])])
    on = sources.fetch_sonarr({"url": "u", "api_key": "k", "require_downloaded": True}, clock).get({"tvdb_id": "5"}, "series")
    off = sources.fetch_sonarr({"url": "u", "api_key": "k", "require_downloaded": False}, clock).get({"tvdb_id": "5"}, "series")
    assert "sonarr.episode_ago" not in on and off["sonarr.episode_ago"] == 2


# ------------------------------------------------------------------ radarr
def test_radarr(monkeypatch, clock):
    fake(monkeypatch, [("/tag", [{"id": 3, "label": "Kids"}]), ("/movie", [
        {"tmdbId": 10, "imdbId": "tt10", "tags": [3], "hasFile": True, "added": iso(-2), "digitalRelease": "2026-12-10",
         "physicalRelease": iso(20), "inCinemas": iso(-90), "movieFile": {"quality": {"quality": {"name": "Bluray-2160p", "resolution": 2160}}}},
        {"tmdbId": 11, "hasFile": False, "movieFile": None, "digitalRelease": "not a date"},
        {"imdbId": "tt12"},
    ])])
    idx = sources.fetch_radarr({"url": "u", "api_key": "k"}, clock)
    a = idx.get({"tmdb_id": "10"}, "movie")
    assert a["radarr.tags"] == ["Kids"] and a["radarr.resolution"] == 2160
    assert a["radarr.digital_ago"] == 8 and a["radarr.release_ago"] == 8
    assert a["radarr.physical_in"] == 20 and a["radarr.cinema_ago"] == 90 and a["radarr.added_ago"] == 2
    b = idx.get({"tmdb_id": "11"}, "movie")
    assert b["radarr.downloaded"] is False and "radarr.quality" not in b
    assert idx.get({"imdb_id": "tt12"}, "movie")["radarr.tags"] == []


# ------------------------------------------------------------------ maintainerr
def test_maintainerr_inline_and_paged(monkeypatch, clock):
    def paged(params):
        return {"totalSize": 1, "items": [{"tmdbId": 7, "addDate": iso(-25)}]}
    fake(monkeypatch, [
        ("/api/collections/media/2/content/", paged),
        ("/api/collections", [
            {"id": 1, "title": "Old films", "isActive": True, "deleteAfterDays": 30, "arrAction": 0, "type": 1,
             "media": [{"tmdbId": 5, "addDate": iso(-20)}, {"tmdbId": 6, "addDate": "garbage"}, {"tmdbId": 7, "addDate": iso(-2)}]},
            {"id": 2, "title": "Faster", "isActive": True, "deleteAfterDays": 30, "arrAction": 1, "type": "movie"},  # no inline media
            {"id": 3, "title": "Review only", "isActive": True, "deleteAfterDays": 10, "arrAction": 4, "type": 1,
             "media": [{"tmdbId": 8, "addDate": iso(-1)}]},
            {"id": 4, "title": "Inactive", "isActive": False, "deleteAfterDays": 10, "type": 1, "media": [{"tmdbId": 9, "addDate": iso(-1)}]},
            {"id": 5, "title": "No timer", "isActive": True, "deleteAfterDays": None, "type": 1, "media": [{"tmdbId": 10, "addDate": iso(-1)}]},
            {"id": 6, "title": "Shows", "isActive": True, "deleteAfterDays": 14, "type": 2, "media": [{"tmdbId": 5, "tvdbId": 50, "addDate": iso(-10)}]},
            {"id": 7, "title": "Overdue", "isActive": True, "deleteAfterDays": 5, "type": 1, "media": [{"tmdbId": 11, "addDate": iso(-40)}]},
        ]),
    ])
    idx = sources.fetch_maintainerr({"url": "u", "deleting_only": True}, clock)
    assert idx.get({"tmdb_id": "5"}, "movie")["maintainerr.delete_in"] == 10
    assert idx.get({"tmdb_id": "7"}, "movie")["maintainerr.delete_in"] == 5          # earliest of two collections
    assert idx.get({"tmdb_id": "7"}, "movie")["maintainerr.collection"] == "Faster"
    assert idx.get({"tmdb_id": "8"}, "movie") == {}                                  # review-only collection
    assert idx.get({"tmdb_id": "9"}, "movie") == {} and idx.get({"tmdb_id": "10"}, "movie") == {}
    assert idx.get({"tvdb_id": "50"}, "series")["maintainerr.delete_in"] == 4        # shows are kept apart from films
    assert idx.get({"tmdb_id": "11"}, "movie")["maintainerr.delete_in"] == 0         # overdue clamps to today
    every = sources.fetch_maintainerr({"url": "u", "deleting_only": False}, clock)
    assert every.get({"tmdb_id": "8"}, "movie")["maintainerr.delete_in"] == 9


# ------------------------------------------------------------------ tautulli
@pytest.mark.parametrize("shape", ["dict", "list"])
def test_tautulli(monkeypatch, clock, shape):
    def api(params):
        if params["cmd"] == "get_home_stats":
            rows = [{"rating_key": 1, "users_watched": 4, "total_plays": 9}, {"rating_key": 2, "users_watched": 1, "total_plays": 1},
                    {"rating_key": 3}] if params["stat_id"] == "popular_movies" else []
            data = {"stat_id": params["stat_id"], "rows": rows}
            return {"response": {"data": data if shape == "dict" else [data]}}
        if params["rating_key"] == 3:
            raise RuntimeError("HTTP 500")
        guids = {1: ["imdb://tt1", "tmdb://100"], 2: [{"id": "tmdb://200"}]}[params["rating_key"]]
        return {"response": {"data": {"guids": guids}}}
    fake(monkeypatch, [("/api/v2", api)])
    idx = sources.fetch_tautulli({"url": "u", "api_key": "k", "days": 30, "count": 50}, clock)
    assert idx.get({"tmdb_id": "100"}, "movie") == {"tautulli.viewers": 4, "tautulli.plays": 9, "tautulli.rank": 1}
    assert idx.get({"tmdb_id": "200"}, "movie")["tautulli.rank"] == 2


# ------------------------------------------------------------------ tracearr
def test_tracearr_shapes_and_paging(monkeypatch, clock):
    pages = {
        None: {"data": [
            {"media_type": "movie", "media": {"tmdb_id": 1}, "user_id": "a", "started_at": iso(-1)},
            {"mediaType": "movie", "media": {"tmdbId": "1"}, "userId": "b", "startedAt": iso(-3)},
            {"media_type": "movie", "media": {"external_ids": {"imdb": "tt2"}}, "user": {"id": "a"}},
            {"media_type": "episode", "show": {"tvdb_id": 30}, "user_id": "a", "started_at": iso(-2)},
            {"media_type": "episode", "show_media_id": "uuid-9", "user_id": "c"},
            {"media_type": "episode", "user_id": "c"},                    # no way to find the show: skipped
            {"media_type": "track", "media": {}, "user_id": "c"},         # music: no ids, skipped
        ], "meta": {"nextCursor": "p2"}},
        "p2": {"data": [{"media_type": "movie", "media": {"tmdb_id": 1}, "user_id": "c", "started_at": iso(0)}],
               "meta": {"nextCursor": None}},
    }
    fake(monkeypatch, [("/media/uuid-9", {"id": "uuid-9", "type": "show", "tvdb_id": 30, "tmdb_id": 300}),
                       ("/history", lambda p: pages[p.get("cursor")])])
    idx = sources.fetch_tracearr({"url": "u", "api_key": "trr_pub_x", "days": 30}, clock)
    a = idx.get({"tmdb_id": "1"}, "movie")
    assert a["tracearr.viewers"] == 3 and a["tracearr.plays"] == 3 and a["tracearr.rank"] == 1
    assert a["tracearr.last_watched_ago"] == 0
    s = idx.get({"tvdb_id": "30"}, "series")
    assert s["tracearr.plays"] >= 1 and s["tracearr.viewers"] >= 1
    assert idx.get({"imdb_id": "tt2"}, "movie")["tracearr.plays"] == 1


def test_tracearr_alt_envelopes(monkeypatch, clock):
    fake(monkeypatch, [("/history", {"items": [{"media_type": "movie", "tmdb_id": 4, "user_id": "x"}], "nextCursor": None})])
    idx = sources.fetch_tracearr({"url": "u", "api_key": "k"}, clock)
    assert idx.get({"tmdb_id": "4"}, "movie")["tracearr.plays"] == 1


# ------------------------------------------------------------------ tmdb
def test_tmdb_keys(monkeypatch, clock):
    calls = fake(monkeypatch, [("/trending/movie/week", lambda p: {"results": [{"id": 1}, {"id": 2}] if p["page"] == 1 else [{"id": 3}]}),
                               ("/trending/tv/week", {"results": [{"id": 9}]})])
    idx = sources.fetch_tmdb({"api_key": "a" * 32, "pages": 2, "window": "bogus"}, clock)
    assert idx.get({"tmdb_id": "3"}, "movie")["tmdb.trending_rank"] == 3
    assert idx.get({"tmdb_id": "9"}, "series")["tmdb.trending_rank"] == 1
    assert idx.get({"tmdb_id": "9"}, "movie") == {}
    assert all(p.get("api_key") == "a" * 32 for _, p in calls)


def test_gather_isolates_failures(monkeypatch):
    def boom(c, clock):
        raise RuntimeError("down")
    monkeypatch.setitem(sources.FETCHERS, "radarr", boom)
    monkeypatch.setitem(sources.FETCHERS, "tmdb", lambda c, clock: sources.Index())
    out, errors = sources.gather({"radarr": {"enabled": True}, "tmdb": {"enabled": True}, "sonarr": {"enabled": False}}, "UTC")
    assert "tmdb" in out and errors == {"radarr": "down"}


def test_bad_timezone_falls_back():
    assert str(Clock("Europe/Lon").tz) == "UTC" and str(Clock("").tz) == "UTC" and str(Clock(None).tz) == "UTC"
    assert str(Clock(" Europe/London ").tz) == "Europe/London"


# ------------------------------------------------------------------ one title (webhooks)
def test_sonarr_one_series_matches_full_fetch(monkeypatch, clock):
    shows = [{"id": 1, "title": "A", "tvdbId": 11, "seasons": [{"seasonNumber": 1}], "tags": [1]},
             {"id": 2, "title": "B", "tvdbId": 22, "seasons": [{"seasonNumber": 1}], "tags": []}]
    eps = [{"seriesId": 1, "seasonNumber": 1, "episodeNumber": 1, "airDateUtc": iso(-3), "hasFile": True},
           {"seriesId": 1, "seasonNumber": 1, "episodeNumber": 2, "airDateUtc": iso(4)},
           {"seriesId": 1, "seasonNumber": 1, "episodeNumber": 3, "airDateUtc": iso(900)},  # outside the calendar window
           {"seriesId": 1, "seasonNumber": 1, "episodeNumber": 4},                            # no air date
           {"seriesId": 2, "seasonNumber": 1, "episodeNumber": 1, "airDateUtc": iso(2)}]
    calls = fake(monkeypatch, [("/tag", [{"id": 1, "label": "4k"}]), ("/series/1", shows[0]), ("/series", shows),
                               ("/calendar", [e for e in eps if e.get("airDateUtc") and e["episodeNumber"] != 3]),
                               ("/episode", lambda p: [e for e in eps if e["seriesId"] == p["seriesId"]])])
    full = sources.fetch_sonarr({"url": "http://s", "api_key": "k"}, clock).get({"tvdb_id": "11"}, "series")
    calls.clear()
    one = sources.fetch_sonarr({"url": "http://s", "api_key": "k"}, clock, series_id=1)
    assert one.get({"tvdb_id": "11"}, "series") == full and full["sonarr.next_episode"] == "S01E02"
    assert one.get({"tvdb_id": "22"}, "series") == {}
    assert not any("/calendar" in u or u.endswith("/series") for u, _ in calls)


def test_radarr_one_movie(monkeypatch, clock):
    movies = [{"id": 1, "tmdbId": 5, "hasFile": True, "movieFile": {"quality": {"quality": {"name": "Bluray-2160p", "resolution": 2160}}}},
              {"id": 2, "tmdbId": 6}]
    calls = fake(monkeypatch, [("/tag", []), ("/movie/1", movies[0]), ("/movie", movies)])
    idx = sources.fetch_radarr({"url": "http://r", "api_key": "k"}, clock, movie_id=1)
    assert idx.get({"tmdb_id": "5"}, "movie")["radarr.resolution"] == 2160 and idx.count == 1
    assert [u for u, _ in calls][-1].endswith("/movie/1")
