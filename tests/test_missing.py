"""Titles a list collection is missing: placeholders with a label, and adding them to Radarr/Sonarr."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import collections, lists, missing, placeholders, store  # noqa: E402
from app.sources import Clock  # noqa: E402
from test_collections import FakeSilo  # noqa: E402

CFG = {"sources": {"radarr": {"enabled": True, "url": "http://radarr", "api_key": "k"},
                   "sonarr": {"enabled": True, "url": "http://sonarr", "api_key": "k"}}}


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DATA", tmp_path)


class FakeArr:
    """Radarr and Sonarr's libraries: tmdb/tvdb id → lookup result (id set = already added)."""
    known = {}
    added = []
    calls = 0

    def __init__(self, conf, kind):
        self.kind = kind

    def lookup(self, e):
        FakeArr.calls += 1
        if e.get("title") == "Boom":
            raise RuntimeError("Radarr: HTTP 503")
        key = e.get("tmdb_id") if self.kind == "movie" else e.get("tvdb_id")
        if key is None and e.get("title"):
            key = next((k for k, v in self.known.items() if v["title"] == e["title"] and v["kind"] == self.kind), None)
        v = self.known.get(key)
        if not v or v["kind"] != self.kind:
            return None
        return {"title": v["title"], "year": 2024, ("tmdbId" if self.kind == "movie" else "tvdbId"): key,
                ("digitalRelease" if self.kind == "movie" else "firstAired"): v.get("out", "2024-01-01T00:00:00Z"),
                "originalLanguage": {"name": v.get("lang", "English")},
                **({"id": 9} if v.get("have") else {})}

    def add(self, found, m):
        FakeArr.added.append((self.kind, found["title"], m["search"]))


@pytest.fixture
def arr(monkeypatch):
    FakeArr.known = {700: {"kind": "movie", "title": "Ailleurs", "lang": "French"}, 701: {"kind": "movie", "title": "Elsewhere"}, 702: {"kind": "movie", "title": "In Radarr", "have": True},
                     703: {"kind": "movie", "title": "Third"}, 901: {"kind": "series", "title": "Far Show"}}
    FakeArr.added, FakeArr.calls = [], 0
    monkeypatch.setattr(missing, "Arr", FakeArr)
    return FakeArr


def col(**m):
    return collections.normalise({"id": "tr", "name": "Trending", "kind": "list",
                                  "list": {"provider": "trakt", "preset": "trending"}, "missing": m})


MISSING = [lists.entry("movie", tmdb=701), lists.entry("movie", tmdb=702), lists.entry("movie", tmdb=703),
           lists.entry("series", tvdb=901), lists.entry("movie", tmdb=799, title="Nobody knows")]


def test_defaults():
    m = missing.defaults({"max_per_run": "900", "label": "  ", "grab": "yes"})
    assert m["max_per_run"] == 50 and m["label"] == "Not in library" and m["grab"] is False and m["search"] is True


def test_placeholders_get_the_label_and_a_cap(arr):
    log = []
    got = missing.handle(CFG, col(placeholders=True, label="Request needed", max_placeholders=3), MISSING, {}, False,
                         log.append, missing.Resolver(CFG))
    assert [(p["kind"], p["id"], p["reason"]) for p in got["placeholders"]] == [
        ("movie", "701", "Request needed"), ("movie", "702", "Request needed"), ("movie", "703", "Request needed")]
    assert arr.added == [] and not log


def test_grab_adds_what_the_arrs_lack_a_few_per_run(arr):
    log = []
    c = col(grab=True, max_per_run=2, search=False)
    got = missing.handle(CFG, c, MISSING, {}, False, log.append, missing.Resolver(CFG))
    assert arr.added == [("movie", "Elsewhere", False), ("movie", "Third", False)]  # In Radarr is skipped
    assert set(got["grabbed"]) == {"movie:701", "movie:703"}
    # next run: only the show is left; nothing is added twice
    got = missing.handle(CFG, c, MISSING, {"grabbed": got["grabbed"]}, False, log.append, missing.Resolver(CFG))
    assert arr.added[-1] == ("series", "Far Show", False) and len(arr.added) == 3


def test_dry_run_only_says(arr):
    log = []
    missing.handle(CFG, col(grab=True), MISSING, {}, True, log.append, missing.Resolver(CFG))
    assert arr.added == [] and any("would add Elsewhere to Radarr" in x for x in log)


def test_lookups_are_remembered_and_misses_retried_later(arr):
    r = missing.Resolver(CFG)
    assert r.resolve(lists.entry("movie", tmdb=701))["title"] == "Elsewhere"
    assert r.resolve(lists.entry("movie", tmdb=799)) is None
    r.save()
    calls = arr.calls
    r2 = missing.Resolver(CFG)
    assert r2.resolve(lists.entry("movie", tmdb=701))["id"] == "701"
    assert r2.resolve(lists.entry("movie", tmdb=799)) is None
    assert arr.calls == calls  # both answered from /data/lookups.json
    assert r2.resolve(lists.entry("movie", title="Boom")) is None and "movie:title:boom:" not in r2.cache  # outage: not remembered
    assert r2.resolve(lists.entry(None, title="Far Show"))["kind"] == "series"  # no kind: tries both


def test_no_arr_means_no_lookups():
    r = missing.Resolver({"sources": {}})
    assert r.resolve(lists.entry("movie", tmdb=701)) is None and not r.cache


# ---------------------------------------------------------------- with the sync and placeholders
def row(cid, title, tmdb, placeholder=False):
    return {"content_id": cid, "title": title, "year": 2024, "kind": "movie", "ids": {"tmdb_id": str(tmdb)},
            "library_ids": ["films"], "fields": {"silo.title": title, **({"placeholder.active": True} if placeholder else {})}}


def test_a_placeholder_shows_in_the_collection_but_still_counts_as_missing():
    c = col()
    rows = [row("p1", "Elsewhere", 701, placeholder=True), row("m2", "Real", 702)]
    members, miss = collections.pick_list(c, rows, MISSING[:2])
    assert [r["content_id"] for r in members] == ["p1", "m2"] and [e["tmdb_id"] for e in miss] == [701]
    # the real file arrives next to the placeholder: the real one is used and it's no longer missing
    members, miss = collections.pick_list(c, rows + [row("m1", "Elsewhere", 701)], MISSING[:2])
    assert [r["content_id"] for r in members] == ["m1", "m2"] and miss == []


def test_sync_records_placeholders_and_placeholders_py_makes_them(arr, monkeypatch, tmp_path):
    monkeypatch.setattr(lists, "read", lambda lst, sources, want=100: MISSING[:3])
    cfg = {**CFG, "timezone": "UTC", "collections": [{"id": "tr", "name": "Trending", "kind": "list",
                                                      "list": {"provider": "trakt", "preset": "trending"},
                                                      "missing": {"placeholders": True, "label": "Request needed"}}]}
    cfg["sources"] = {**CFG["sources"], "placeholders": {"enabled": True, "movies": False, "shows": False,
                                                         "movies_dir": str(tmp_path / "pm"), "tv_dir": str(tmp_path / "pt")}}
    (tmp_path / "pm").mkdir()
    (tmp_path / "pt").mkdir()
    collections.sync(cfg, FakeSilo(), [row("m2", "In Radarr", 702)], False, lambda s: None)
    st = collections.load_state()["tr"]
    assert [p["id"] for p in st["placeholders"]] == ["701", "703"]
    wanted = missing.placeholder_wanted(cfg)
    assert set(wanted) == {"movie:701", "movie:703"} and wanted["movie:701"]["reason"] == "Request needed"
    placeholders.sync(cfg)
    assert (tmp_path / "pm" / "Elsewhere (2024) {tmdb-701}").is_dir()
    idx = placeholders.fetch(cfg["sources"]["placeholders"], Clock("UTC"))
    f = idx.get({"tmdb_id": "701"}, "movie")
    assert f["placeholder.active"] and f["placeholder.reason"] == "Request needed" and "placeholder.release_in" not in f
    # switched off: the placeholders go at the next placeholder sync
    cfg["collections"][0]["missing"]["placeholders"] = False
    placeholders.sync(cfg)
    assert not (tmp_path / "pm" / "Elsewhere (2024) {tmdb-701}").exists()


def test_the_not_in_library_overlay_is_added_once():
    cfg = store.load_config()
    cfg["overlays"] = [o for o in cfg["overlays"] if o["name"] != "Not in library"]
    store.save_config(cfg)
    assert not any(o["name"] == "Not in library" for o in store.load_config()["overlays"])
    cfg = store.load_config()
    cfg["collections"] = [{"id": "x", "name": "X", "kind": "list", "list": {"provider": "imdb", "preset": "top"},
                           "missing": {"placeholders": True}}]
    store.save_config(cfg)
    cfg = store.load_config()
    assert cfg["overlays"][0]["name"] == "Not in library" and cfg["missing_overlay_added"]
    cfg["overlays"] = cfg["overlays"][1:]
    store.save_config(cfg)
    assert not any(o["name"] == "Not in library" for o in store.load_config()["overlays"])


def test_arr_options_endpoint():
    from fastapi.testclient import TestClient
    from app import main
    c = TestClient(main.app)
    assert c.get("/api/collections/arr/radarr").status_code == 409
    assert c.get("/api/collections/arr/lidarr").status_code == 404


def test_missing_titles_in_other_languages_are_left_out(arr):
    c = col(placeholders=True, grab=True, search=False)  # not searched for: it still gets a placeholder
    c["languages"] = ["en"]
    got = missing.handle(CFG, c, [lists.entry("movie", tmdb=700), lists.entry("movie", tmdb=701)], {}, False,
                         lambda s: None, missing.Resolver(CFG))
    assert [p["id"] for p in got["placeholders"]] == ["701"] and arr.added == [("movie", "Elsewhere", False)]


def test_missing_titles_in_left_out_languages_are_skipped(arr):
    c = col(placeholders=True, grab=False)
    c["languages"], c["languages_mode"] = ["en"], "not"
    got = missing.handle(CFG, c, [lists.entry("movie", tmdb=700), lists.entry("movie", tmdb=701)], {}, False,
                         lambda s: None, missing.Resolver(CFG))
    assert [p["id"] for p in got["placeholders"]] == ["700"]


def test_missing_titles_outside_the_year_range_are_skipped(arr):
    c = col(placeholders=True, grab=False)
    c["languages"], c["years"] = [], {"from": 2025, "to": None}
    entries = [lists.entry("movie", tmdb=701), lists.entry("movie", tmdb=700, year=2026)]  # Radarr says 2024 for 701
    got = missing.handle(CFG, c, entries, {}, False, lambda s: None, missing.Resolver(CFG))
    assert [p["id"] for p in got["placeholders"]] == ["700"]


def test_titles_being_grabbed_skip_the_placeholder_until_the_grace_runs_out(arr, monkeypatch):
    FakeArr.known[704] = {"kind": "movie", "title": "Not Out Yet", "out": "2099-01-01T00:00:00Z"}  # in cinemas, say, but not digital
    c = col(placeholders=True, grab=True, max_per_run=1)
    todo = MISSING[:3] + [lists.entry("movie", tmdb=704)]
    got = missing.handle(CFG, c, todo, {}, False, lambda _: None, missing.Resolver(CFG))
    # Elsewhere is added this run, Third waits its turn: neither gets a placeholder.
    # In Radarr was added by hand (no telling when it comes); Not Out Yet won't download yet.
    assert sorted(p["id"] for p in got["placeholders"]) == ["702", "704"]
    assert set(got["grabbed"]) == {"movie:701"}
    # 7 hours on, Elsewhere still isn't on Silo: now it gets one
    old = {k: v - 7 * 3600 for k, v in got["grabbed"].items()}
    got = missing.handle(CFG, c, todo, {"grabbed": old}, False, lambda _: None, missing.Resolver(CFG))
    assert "701" in [p["id"] for p in got["placeholders"]] and "703" not in [p["id"] for p in got["placeholders"]]


def test_out_follows_the_digital_release_date():
    now = 1_800_000_000
    assert missing.is_out({"out_at": "2020-05-01T00:00:00Z"}, now)
    assert not missing.is_out({"out_at": "2099-05-01T00:00:00Z"}, now)
    assert not missing.is_out({"out_at": None}, now) and not missing.is_out({}, now)  # no digital date: not out


def test_no_search_or_no_grab_still_makes_placeholders(arr):
    for m in ({"grab": False}, {"grab": True, "search": False}):
        got = missing.handle(CFG, col(placeholders=True, **m), MISSING[:3], {}, False, lambda _: None, missing.Resolver(CFG))
        assert len(got["placeholders"]) == 3
