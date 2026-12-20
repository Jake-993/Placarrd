"""Lists Placarrd reads itself (Trakt, Simkl, Seerr, IMDb, Letterboxd) and the collections made from them."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import collections, lists, store  # noqa: E402
from test_collections import FakeSilo  # noqa: E402


def row(cid, title, kind="movie", year=2024, **ids):
    return {"content_id": cid, "title": title, "year": year, "kind": kind, "ids": ids,
            "library_ids": ["films" if kind == "movie" else "tv"], "fields": {"silo.title": title}}


ROWS = [
    row("m1", "Saltmarsh", tmdb_id=501, imdb_id="tt0000501"),
    row("m2", "Orchard", tmdb_id=502),
    row("m3", "Fault Lines", year=2020, tmdb_id=503),
    row("s1", "Northline", kind="series", tvdb_id=1001, tmdb_id=301),
]
ENTRIES = [
    lists.entry("movie", tmdb=502, title="Orchard"),
    lists.entry("movie", tmdb=999, title="Not Here", year=2023),
    lists.entry("series", tvdb=1001, title="Northline"),
    lists.entry("movie", imdb="tt0000501", title="Saltmarsh"),
    lists.entry("movie", tmdb=502, title="Orchard"),  # twice on the list: once in the collection
]


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DATA", tmp_path)


@pytest.fixture
def reads(monkeypatch):
    """Replace the network: lists.read returns what the test puts in reads['entries']."""
    box = {"entries": list(ENTRIES), "calls": 0, "fail": None}

    def fake(lst, sources, want=100):
        box["calls"] += 1
        if box["fail"]:
            raise lists.ListError(box["fail"])
        return box["entries"]
    monkeypatch.setattr(lists, "read", fake)
    return box


def run(silo, cols, rows=ROWS, dry=False):
    log = []
    counts = collections.sync({"collections": cols, "sources": {}}, silo, rows, dry, log.append)
    return counts, log


def trakt(**kw):
    return {"id": "tt", "name": "Trending on Trakt", "kind": "list",
            "list": {"provider": "trakt", "preset": "trending", "media_type": "all"}, **kw}


# ---------------------------------------------------------------- matching
def test_matcher_uses_any_id_then_title_and_year():
    m = lists.Matcher(ROWS)
    assert m.find(lists.entry("movie", imdb="tt0000501"))["content_id"] == "m1"
    assert m.find(lists.entry(None, tvdb=1001))["content_id"] == "s1"
    assert m.find(lists.entry("series", tmdb=501)) is None  # same number, other kind
    assert m.find(lists.entry("movie", title="Fault Lines", year=2021))["content_id"] == "m3"  # a year out is fine
    assert m.find(lists.entry("movie", title="Fault Lines", year=2012)) is None
    assert m.find(lists.entry("movie", title="fault-lines"))["content_id"] == "m3"


def test_pick_list_keeps_list_order_and_reports_missing():
    col = collections.normalise(trakt())
    members, missing = collections.pick_list(col, ROWS, ENTRIES)
    assert [r["content_id"] for r in members] == ["m2", "s1", "m1"]
    assert [e["title"] for e in missing] == ["Not Here"]
    col = collections.normalise(trakt(applies="movie", limit=1))
    members, missing = collections.pick_list(col, ROWS, ENTRIES)
    assert [r["content_id"] for r in members] == ["m2"] and len(missing) == 1


# ---------------------------------------------------------------- syncing
def test_read_list_becomes_a_manual_collection_in_order(reads):
    silo = FakeSilo()
    counts, _ = run(silo, [trakt()])
    (sid, col), = silo.cols.items()
    assert col["collection_type"] == "manual" and col["slug"] == "placarrd-tt"
    assert silo.members[sid] == ["m2", "s1", "m1"]
    st = collections.load_state()["tt"]
    assert st["count"] == 3 and st["missing"] == 1 and st["missing_titles"][0]["title"] == "Not Here"
    # the list changes order: Silo follows
    reads["entries"] = [ENTRIES[3], ENTRIES[0]]
    store._write(collections.LIST_CACHE, {})  # as if the schedule says to read it again
    run(silo, [trakt()])
    assert silo.members[sid] == ["m1", "m2"]


def test_list_is_read_on_its_schedule_and_falls_back_on_failure(reads):
    silo = FakeSilo()
    run(silo, [trakt()])
    run(silo, [trakt()])
    assert reads["calls"] == 1  # cached for a day
    run(silo, [trakt(list={"provider": "trakt", "preset": "popular"})])
    assert reads["calls"] == 2  # a different list is read straight away
    reads["fail"] = "api.trakt.tv: HTTP 503"
    got = collections.read_list(collections.normalise(trakt(list={"provider": "trakt", "preset": "popular"})), {}, force=True)
    assert got["error"] and len(got["entries"]) == len(ENTRIES)
    counts, log = run(silo, [trakt(list={"provider": "trakt", "preset": "anticipated"})])
    assert counts["failed"] == 1 and "503" in collections.load_state()["tt"]["error"]


def test_empty_read_list_stays_off_silo(reads):
    silo = FakeSilo()
    reads["entries"] = [ENTRIES[1]]
    run(silo, [trakt()])
    assert silo.cols == {} and collections.load_state()["tt"]["missing"] == 1


def test_seerr_one_collection_per_person(reads):
    silo = FakeSilo()
    sam, alex = {"id": "1", "name": "Sam"}, {"id": "2", "name": "Alex"}
    reads["entries"] = [dict(ENTRIES[0], user=sam), dict(ENTRIES[2], user=alex), dict(ENTRIES[3], user=sam),
                        dict(ENTRIES[1], user=alex)]
    col = {"id": "rq", "name": "{user}'s requests", "kind": "list", "list": {"provider": "seerr", "preset": "per_user"},
           "rows": {"home": True}}
    run(silo, [col])
    by_title = {c["title"]: c for c in silo.cols.values()}
    assert set(by_title) == {"Sam's requests", "Alex's requests"}
    assert silo.members[by_title["Sam's requests"]["id"]] == ["m2", "m1"]
    assert by_title["Alex's requests"]["slug"] == "placarrd-rq-2"
    assert not silo._secs()  # people's collections get no rows
    st = collections.load_state()
    assert st["rq"]["people"] == 2 and st["rq"]["missing"] == 1 and st["rq:1"]["count"] == 2
    # Alex's requests go: their collection goes
    reads["entries"] = reads["entries"][:1] + reads["entries"][2:3]
    store._write(collections.LIST_CACHE, {})
    run(silo, [col])
    assert [c["title"] for c in silo.cols.values()] == ["Sam's requests"]
    # switched to one collection for everyone: the per-person ones are replaced
    store._write(collections.LIST_CACHE, {})
    run(silo, [{**col, "name": "Requests", "list": {"provider": "seerr", "preset": "everyone"}}])
    assert [c["title"] for c in silo.cols.values()] == ["Requests"] and "rq:1" not in collections.load_state()
    # and removing the collection removes it from Silo
    run(silo, [])
    assert silo.cols == {}


def test_imported_lists_still_go_to_silo(reads):
    silo = FakeSilo()
    run(silo, [{"id": "tm", "name": "TMDB", "kind": "list", "list": {"provider": "tmdb", "preset": "popular"}}])
    (col,) = silo.cols.values()
    assert col.get("kind") == "tmdb" and reads["calls"] == 0


def test_normalise_list_presets():
    c = collections.normalise({"kind": "list", "list": {"provider": "trakt", "preset": "nonsense", "status": "x"}})
    assert c["list"]["preset"] == "trending" and c["list"]["status"] == "all"
    c = collections.normalise({"kind": "list", "list": {"provider": "letterboxd"}})
    assert c["list"]["preset"] == "list" and collections.read_by_placarrd(c)
    assert not collections.read_by_placarrd(collections.normalise({"kind": "list", "list": {"provider": "mdblist"}}))


# ---------------------------------------------------------------- readers
class Resp:
    def __init__(self, data=None, text="", status=200, headers=None):
        self._data, self.text, self.status_code, self.headers = data, text, status, headers or {}
        self.ok = status < 400

    def json(self):
        return self._data


class FakeSession:
    def __init__(self, routes):
        self.routes, self.headers, self.seen = routes, {}, []

    def get(self, url, params=None, timeout=None):
        self.seen.append((url, params))
        for k, v in self.routes.items():
            if url.endswith(k):
                return v(params or {}) if callable(v) else v
        return Resp(status=404)


def use(monkeypatch, routes):
    s = FakeSession(routes)
    monkeypatch.setattr(lists, "_session", lambda headers=None: s)
    return s


def test_trakt_charts_and_lists(monkeypatch):
    movie = lambda n: {"title": f"M{n}", "year": 2024, "ids": {"tmdb": n, "imdb": f"tt{n:07d}"}}
    show = lambda n: {"title": f"S{n}", "year": 2023, "ids": {"tmdb": n, "tvdb": n + 1}}
    s = use(monkeypatch, {
        "/movies/trending": Resp([{"watchers": 9, "movie": movie(1)}, {"watchers": 5, "movie": movie(2)}]),
        "/shows/trending": Resp([{"watchers": 7, "show": show(10)}]),
        "/movies/popular": Resp([movie(3)]),
        "/users/sam/lists/faves/items": Resp([{"type": "movie", "movie": movie(4)}, {"type": "show", "show": show(11)},
                                              {"type": "person", "person": {"name": "x"}}]),
    })
    got = lists.read_trakt({"preset": "trending", "media_type": "all"}, {"client_id": "k"}, 50)
    assert [(e["kind"], e["tmdb_id"]) for e in got] == [("movie", 1), ("series", 10), ("movie", 2)]
    got = lists.read_trakt({"preset": "popular", "media_type": "movie"}, {"client_id": "k"}, 50)
    assert got[0]["kind"] == "movie" and got[0]["imdb_id"] == "tt0000003"
    got = lists.read_trakt({"preset": "list", "url": "https://trakt.tv/users/sam/lists/faves?sort=rank"}, {"client_id": "k"}, 50)
    assert [e["tmdb_id"] for e in got] == [4, 11]
    with pytest.raises(lists.ListError, match="client ID"):
        lists.read_trakt({"preset": "trending"}, {}, 50)
    with pytest.raises(lists.ListError, match="Trakt list link"):
        lists.read_trakt({"preset": "list", "url": "https://example.com"}, {"client_id": "k"}, 50)
    assert all(p.get("limit") == 100 for u, p in s.seen if "boxoffice" not in u)


def test_simkl_trending(monkeypatch):
    use(monkeypatch, {
        "/discover/trending/movies/week_100.json": Resp([{"title": "A", "year": 2024, "ids": {"simkl_id": 1, "tmdb": "77", "imdb": "tt0000077"}}]),
        "/trending/tv_week.json": Resp([{"title": "B", "ids": {"simkl_id": 2, "tvdb": "88"}}]),
    })
    got = lists.read_simkl({"preset": "week", "media_type": "all"}, {"client_id": "k"}, 50)
    assert [(e["kind"], e["tmdb_id"] or e["tvdb_id"]) for e in got] == [("movie", 77), ("series", 88)]


def test_seerr_requests_with_people(monkeypatch):
    def page(p):
        if p["skip"] == 0:
            return Resp({"pageInfo": {"pages": 2}, "results": [
                {"status": 2, "type": "movie", "media": {"tmdbId": 501}, "requestedBy": {"id": 1, "displayName": "Sam"}},
                {"status": 3, "type": "movie", "media": {"tmdbId": 502}, "requestedBy": {"id": 1, "displayName": "Sam"}}]})
        return Resp({"pageInfo": {"pages": 2}, "results": [
            {"status": 1, "type": "tv", "media": {"tmdbId": 301, "tvdbId": 1001}, "requestedBy": {"id": 2, "email": "alex@example.com"}}]})
    s = use(monkeypatch, {"/api/v1/request": page})
    got = lists.read_seerr({"status": "approved", "media_type": "all"}, {"url": "http://seerr:5055/", "api_key": "k"}, 100)
    assert [(e["kind"], e["tmdb_id"], e["user"]["name"]) for e in got] == [("movie", 501, "Sam"), ("series", 301, "alex")]
    assert s.seen[0][1]["filter"] == "approved"
    groups = collections.by_person(got)
    assert [g["name"] for g in groups.values()] == ["Sam", "alex"]


def test_imdb_list_from_next_data(monkeypatch):
    def page(n):
        blob = {"props": {"pageProps": {"mainColumnData": {"list": {"titleListItemSearch": {"edges": [
            {"listItem": {"id": f"tt{n}00001", "titleText": {"text": f"Film {n}"}, "releaseYear": {"year": 2020},
                          "titleType": {"id": "movie"}}},
            {"listItem": {"id": f"tt{n}00002", "titleText": {"text": f"Show {n}"}, "titleType": {"id": "tvSeries"}}}]}}}}}}
        return f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(blob)}</script></html>'
    use(monkeypatch, {"/list/ls012345678/": lambda p: Resp(text=page(p.get("page", 1) if p.get("page", 1) < 3 else 1))})
    got = lists.read_imdb({"preset": "list", "url": "https://www.imdb.com/list/ls012345678/?ref_=x"}, {}, 100)
    assert [(e["imdb_id"], e["kind"]) for e in got] == [("tt100001", "movie"), ("tt100002", "series"),
                                                        ("tt200001", "movie"), ("tt200002", "series")]
    use(monkeypatch, {"/chart/top/": Resp(text='<a href="/title/tt0111161/">x</a><a href="/title/tt0068646/">y</a><a href="/title/tt0111161/">')})
    got = lists.read_imdb({"preset": "top"}, {}, 100)
    assert [e["imdb_id"] for e in got] == ["tt0111161", "tt0068646"] and got[0]["kind"] == "movie"


def test_letterboxd_list(monkeypatch):
    item = ('<li class="posteritem"><div class="react-component" data-component-class="LazyPoster" data-film-id="{i}" '
            'data-item-name="{name}" data-item-full-display-name="{name} ({year})" data-target-link="/film/{slug}/"></div></li>')
    page1 = item.format(i=1, name="Saltmarsh", year=2024, slug="saltmarsh") + item.format(i=2, name="Tom &amp; Jerry", year=1999, slug="tj")
    use(monkeypatch, {"/sam/list/faves/": Resp(text=page1), "/sam/list/faves/page/2/": Resp(text="<ul></ul>")})
    got = lists.read_letterboxd({"preset": "list", "url": "https://letterboxd.com/sam/list/faves/"}, {}, 100)
    assert [(e["title"], e["year"], e["slug"]) for e in got] == [("Saltmarsh", 2024, "saltmarsh"), ("Tom & Jerry", 1999, "tj")]
    assert lists.Matcher(ROWS).find(got[0])["content_id"] == "m1"


def test_read_needs_the_source_turned_on():
    with pytest.raises(lists.ListError, match="Trakt in Settings"):
        lists.read({"provider": "trakt"}, {"trakt": {"enabled": False, "client_id": "k"}})


def test_preview_and_meta_through_the_api(reads, monkeypatch):
    from fastapi.testclient import TestClient
    from app import main
    monkeypatch.setattr(main, "_plan", lambda refresh=False: ROWS)
    c = TestClient(main.app)
    meta = c.get("/api/meta").json()
    assert "trakt" in meta["lists"]["providers"] and any(s["key"] == "seerr" for s in meta["sources"])
    res = c.post("/api/collections/preview", json={"collection": trakt()}).json()
    assert res["count"] == 3 and res["missing"] == 1 and res["listed"] == len(ENTRIES)
    assert [x["content_id"] for x in res["items"]] == ["m2", "s1", "m1"]
    reads["fail"] = "nope"
    r = c.post("/api/collections/preview", json={"collection": trakt(id="other", list={"provider": "imdb", "preset": "top"})})
    assert r.status_code == 502
    assert c.post("/api/test/trakt").json()["ok"] is False


def test_rows_tab_is_quiet_when_silo_has_no_sections_api(monkeypatch):
    from fastapi.testclient import TestClient
    from app import collections_api, main
    from app.clients import ApiError

    class NoSections:
        def sections(self, scope, lib=None):
            e = ApiError("Silo GET /api/v2/admin/sections: HTTP 404")
            e.status = 404
            raise e
    monkeypatch.setattr(collections_api, "_silo", lambda: NoSections())
    r = TestClient(main.app).get("/api/collections/rows?scope=home")
    assert r.status_code == 200 and r.json()["rows"] == [] and r.json()["unsupported"] is True


# ---------------------------------------------------------------- language and order
def lang_row(cid, title, lang, kind="movie", tmdb=None, **fields):
    r = row(cid, title, kind, tmdb_id=tmdb)
    if lang:
        r["fields"]["silo.language"] = lang
    r["fields"].update(fields)
    return r


def test_language_from_the_list_first_then_silo():
    rows = [lang_row("a", "Amelie", "fr", tmdb=1), lang_row("b", "Brick", "en", tmdb=2), lang_row("c", "Cure", None, tmdb=3),
            lang_row("d", "Dune", "en", tmdb=4)]
    entries = [lists.entry("movie", tmdb=1, language="fr"), lists.entry("movie", tmdb=2), lists.entry("movie", tmdb=3),
               lists.entry("movie", tmdb=4, language="English"), lists.entry("movie", tmdb=9, language="ja"),
               lists.entry("movie", tmdb=8, language="en")]
    col = collections.normalise(trakt(languages=["en", "English", "nonsense"]))
    assert col["languages"] == ["en"]
    members, missing = collections.pick_list(col, rows, entries)
    # Amelie: the list says French. Brick: Silo says English. Cure: nobody knows, so it's kept.
    assert [r["content_id"] for r in members] == ["b", "c", "d"]
    assert [e["tmdb_id"] for e in missing] == [8]  # the Japanese one isn't even missing
    # Silo disagrees with the list: the list wins
    members, _ = collections.pick_list(col, [lang_row("a", "Amelie", "en", tmdb=1)], [entries[0]])
    assert members == []


def test_rules_collections_filter_by_silo_language():
    rows = [lang_row("a", "A", "fr", **{"silo.rating_imdb": 8}), lang_row("b", "B", "en", **{"silo.rating_imdb": 7})]
    col = {"id": "x", "name": "X", "conditions": [{"field": "silo.rating_imdb", "op": "gte", "value": "1"}], "languages": ["fr"]}
    assert [r["content_id"] for r in collections.pick(col, rows)] == ["a"]


def test_list_order_options():
    from datetime import date
    rows = [lang_row(c, c.upper(), "en", tmdb=i, **{"silo.added_ago": a}) for i, (c, a) in enumerate([("a", 30), ("b", 2), ("c", 9)], 1)]
    entries = [lists.entry("movie", tmdb=i) for i in (1, 2, 3)]
    keep = collections.pick_list(collections.normalise(trakt()), rows, entries)[0]
    assert [r["content_id"] for r in keep] == ["a", "b", "c"]  # the list's order
    newest = collections.pick_list(collections.normalise(trakt(sort={"field": "silo.added_ago"})), rows, entries)[0]
    assert [r["content_id"] for r in newest] == ["b", "c", "a"]
    col = collections.normalise(trakt(sort={"field": "random"}))
    day1 = [r["content_id"] for r in collections.pick_list(col, rows * 1, entries, date(2026, 12, 18))[0]]
    again = [r["content_id"] for r in collections.pick_list(col, rows, entries, date(2026, 12, 18))[0]]
    assert day1 == again and sorted(day1) == ["a", "b", "c"]  # stable within a day
    # the browser's preview shuffles with the same hash
    assert collections.fnv("tr:2026-12-18:c00012") == 1731535235


def test_trakt_gives_the_language(monkeypatch):
    use(monkeypatch, {"/movies/trending": Resp([{"movie": {"title": "A", "language": "ko", "ids": {"tmdb": 1}}}]),
                      "/shows/trending": Resp([])})
    got = lists.read_trakt({"preset": "trending", "media_type": "all"}, {"client_id": "k"}, 10)
    assert got[0]["language"] == "ko"


def test_not_these_languages_leaves_them_out():
    rows = [lang_row("a", "A", "fr", **{"silo.rating_imdb": 8}), lang_row("b", "B", "en", **{"silo.rating_imdb": 7}),
            lang_row("c", "C", None, **{"silo.rating_imdb": 6})]
    col = collections.normalise({"id": "x", "name": "X", "conditions": [{"field": "silo.rating_imdb", "op": "gte", "value": "1"}],
                                 "languages": ["fr"], "languages_mode": "not"})
    assert col["languages_mode"] == "not"
    assert [r["content_id"] for r in collections.pick(col, rows)] == ["b", "c"]  # unknown language still passes
    assert collections.normalise({"id": "y", "languages_mode": "weird"})["languages_mode"] == "only"


def test_every_iso_language_is_named():
    from app import languages
    assert len(languages.NAMES) > 180
    assert languages.code("Yoruba") == "yo" and languages.code("ka") == "ka" and languages.code("Farsi") == "fa"
    assert languages.name("cy") == "Welsh"


def test_new_collections_start_on_english_only(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app import main
    monkeypatch.setattr(store, "DATA", tmp_path)
    c = TestClient(main.app)
    made = c.post("/api/collections", json={"name": "New"}).json()
    assert made["languages"] == ["en"] and made["languages_mode"] == "only"
    anyl = c.post("/api/collections", json={"name": "Any", "languages": []}).json()
    assert anyl["languages"] == []


def test_whole_list_limit_counts_placeholders_and_preview_shows_what_makes_it():
    from app import collections_api
    rows = [lang_row(c, c.upper(), "en", tmdb=i) for i, c in ((1, "a"), (3, "c"), (5, "e"))]
    entries = [lists.entry("movie", tmdb=i, title=f"T{i}") for i in range(1, 7)]
    only = collections.normalise(trakt(limit=2, languages=[]))
    res = collections_api.list_preview(only, rows, entries)
    assert [i["content_id"] for i in res["items"]] == ["a", "c"] and res["over_limit"] == 1  # e is on Silo but over the limit
    assert [m["tmdb_id"] for m in res["missing_items"]] == [2, 4, 6] and not res["whole"]
    whole = collections.normalise(trakt(limit=4, languages=[], missing={"placeholders": True}))
    res = collections_api.list_preview(whole, rows, entries)
    assert [i.get("content_id") or f"ph{i['tmdb_id']}" for i in res["items"]] == ["a", "ph2", "c", "ph4"]
    assert res["count"] == 2 and res["placeholders"] == 2 and res["over_limit"] == 2
    members, missing = collections.pick_list(whole, rows, entries)
    assert [e["tmdb_id"] for e in missing] == [2, 4]  # only placeholders that make the cut


def test_genre_include_and_exclude():
    rows = [lang_row("a", "A", "en", tmdb=1, **{"silo.genres": ["Drama"]}), lang_row("b", "B", "en", tmdb=2, **{"silo.genres": ["Horror", "Drama"]}),
            lang_row("c", "C", "en", tmdb=3), lang_row("d", "D", "en", tmdb=4, **{"silo.genres": ["Comedy"]})]
    entries = [lists.entry("movie", tmdb=i) for i in (1, 2, 3, 4)] + [lists.entry("movie", tmdb=9, genres=["horror"])]
    col = collections.normalise(trakt(languages=[], genres={"include": ["Drama", "Comedy"], "exclude": ["Horror"]}))
    members, missing = collections.pick_list(col, rows, entries)
    assert [r["content_id"] for r in members] == ["a", "c", "d"]  # C has no genre data: kept
    assert missing == []  # the list says 9 is horror
    # the list's genres win over Silo's
    members, _ = collections.pick_list(col, [lang_row("a", "A", "en", tmdb=1, **{"silo.genres": ["Drama"]})], [lists.entry("movie", tmdb=1, genres=["Science Fiction"])])
    assert members == []


def test_release_year_filter():
    assert collections.normalise({"years": {"from": "2025", "to": None}})["years"] == {"from": 2025, "to": None}
    assert collections.normalise({"years": {"from": 2010, "to": 1990}})["years"] == {"from": 1990, "to": 2010}  # swapped
    assert collections.normalise({"years": {"from": "soon", "to": 99}})["years"] == {"from": None, "to": None}
    assert collections.normalise({})["years"] == {"from": None, "to": None}

    def yr(cid, tmdb, year):
        r = lang_row(cid, cid.upper(), "en", tmdb=tmdb)
        r["year"] = year
        return r
    rows = [yr("a", 1, 1994), yr("b", 2, 2003), yr("c", 3, 2025), yr("d", 4, None)]
    # a list: the list's year wins, else Silo's; unknown years are kept
    entries = [lists.entry("movie", tmdb=1), lists.entry("movie", tmdb=2, year=1999), lists.entry("movie", tmdb=3),
               lists.entry("movie", tmdb=4), lists.entry("movie", tmdb=8, year=2026), lists.entry("movie", tmdb=9, year=1980)]
    col = collections.normalise(trakt(languages=[], years={"from": 2000}))
    members, missing = collections.pick_list(col, rows, entries)
    assert [r["content_id"] for r in members] == ["c", "d"]
    assert [e["tmdb_id"] for e in missing] == [8]
    col = collections.normalise(trakt(languages=[], years={"to": 1999}))
    assert [r["content_id"] for r in collections.pick_list(col, rows, entries)[0]] == ["a", "b", "d"]
    # rules
    rules = {"id": "r", "kind": "rules", "applies": "movie", "conditions": [{"field": "silo.title", "op": "exists"}], "languages": []}
    assert [r["content_id"] for r in collections.pick({**rules, "years": {"from": 2000, "to": 2024}}, rows)] == ["b", "d"]
    assert [r["content_id"] for r in collections.pick({**rules, "years": {"from": 2025}}, rows)] == ["c", "d"]
    assert len(collections.pick(rules, rows)) == 4


def test_blocklist_this_collection_or_every_one(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app import blocklist, main
    monkeypatch.setattr(store, "DATA", tmp_path)
    rows = [lang_row(c, c.upper(), "en", tmdb=i) for i, c in ((1, "a"), (2, "b"), (3, "c"))]
    entries = [lists.entry("movie", tmdb=i, title=f"T{i}") for i in (1, 2, 3, 4)]
    col = collections.normalise(trakt(languages=[]))
    c = TestClient(main.app)
    store.save_config({**store.load_config(), "collections": [trakt()]})
    assert c.post("/api/blocklist", json={"item": {"content_id": "a", "ids": {"tmdb_id": "1"}, "title": "A"}, "scope": col["id"]}).status_code == 201
    b = c.post("/api/blocklist", json={"item": {"tmdb_id": 4, "title": "T4"}, "scope": "all"}).json()
    assert c.post("/api/blocklist", json={"item": {"title": "x"}}).status_code == 400
    assert c.post("/api/blocklist", json={"item": {"tmdb_id": 5}, "scope": "nope"}).status_code == 404
    members, missing = collections.pick_list(col, rows, entries)
    assert [r["content_id"] for r in members] == ["b", "c"] and missing == []
    other = collections.normalise(trakt(id="other", languages=[]))
    assert [r["content_id"] for r in collections.pick_list(other, rows, entries)[0]] == ["a", "b", "c"]
    assert len(c.get("/api/blocklist").json()) == 2
    c.patch(f"/api/blocklist/{b['id']}", json={"scope": col["id"]})
    assert [e["tmdb_id"] for e in collections.pick_list(other, rows, entries)[1]] == [4]
    c.delete(f"/api/blocklist/{b['id']}")
    assert len(blocklist.load()) == 1
