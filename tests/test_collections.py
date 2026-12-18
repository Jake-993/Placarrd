"""Collections: picking titles and keeping Silo in step."""
import sys
from pathlib import Path

import re

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import collections, store  # noqa: E402
from app.clients import ApiError  # noqa: E402


def row(cid, title, kind="series", libs=("tv",), **fields):
    return {"content_id": cid, "title": title, "year": 2024, "kind": kind, "library_ids": list(libs),
            "fields": {"silo.title": title, **fields}}


ROWS = [
    row("a", "Alpha", **{"tracearr.rank": 3}),
    row("b", "Bravo", **{"tracearr.rank": 1}),
    row("c", "Charlie"),
    row("d", "Delta", kind="movie", libs=("films",), **{"tracearr.rank": 2}),
]


def most_watched(**kw):
    base = {"id": "mw", "name": "Most watched", "conditions": [{"field": "tracearr.rank", "op": "exists"}],
            "sort": {"field": "tracearr.rank", "dir": "asc"}, "limit": 10}
    return {**base, **kw}


class FakeSilo:
    def __init__(self):
        self.cols = {}
        self.members = {}
        self.calls = []
        self.posters = {}
        self.in_use = set()
        self.n = 0

    def libraries(self):
        return [{"id": "tv", "name": "Shows", "type": "series"}, {"id": "films", "name": "Movies", "type": "movie"}]

    def admin_collections(self):
        return [dict(c, item_count=len(self.members.get(c["id"], []))) for c in self.cols.values()]

    @staticmethod
    def _as_silo(body):
        """As real Silo: management fields only stick for its own managed modes, slugs default to the title."""
        body = dict(body)
        if body.get("management_mode") not in ("section", "template_bundle"):
            body.pop("management_source", None)
            body.pop("management_key", None)
        return body

    def _slug(self, want):
        taken = {c.get("slug") for c in self.cols.values()}
        slug, n = want, 1
        while slug in taken:
            n += 1
            slug = f"{want}-{n}"
        return slug

    def create_collection(self, body):
        if any(c["title"].casefold() == body["title"].casefold() for c in self.cols.values()):
            e = ApiError("Silo POST /api/v2/admin/collections: HTTP 422 Another collection in Movies already has this name")
            e.status = 422
            raise e
        self.n += 1
        cid = f"s{self.n}"
        body = self._as_silo(body)
        body["slug"] = self._slug(body.get("slug") or re.sub(r"[^a-z0-9]+", "-", body["title"].lower()).strip("-"))
        self.cols[cid] = {"id": cid, **body}
        self.members[cid] = []
        self.calls.append(("create", body["title"]))
        return self.cols[cid]

    def update_collection(self, cid, body):
        self.cols[cid].update(self._as_silo(body))
        self.calls.append(("update", cid, tuple(sorted(body))))
        return self.cols[cid]

    def delete_collection(self, cid):
        if cid in self.in_use or self.delete_collection_rows_first(cid):
            e = ApiError("in use")
            e.status = 409
            raise e
        self.cols.pop(cid)
        self.calls.append(("delete", cid))

    def collection_members(self, cid):
        return list(self.members[cid])

    def add_member(self, cid, item, position):
        assert isinstance(position, int)
        self.members[cid].insert(position, item)

    def set_collection_poster(self, cid, jpeg):
        assert jpeg[:2] == b"\xff\xd8"
        self.posters[cid] = jpeg
        self.calls.append(("poster", cid))

    def clear_collection_poster(self, cid):
        self.posters.pop(cid, None)
        self.calls.append(("clear poster", cid))

    def remove_member(self, cid, item):
        self.members[cid].remove(item)

    def order_members(self, cid, ids):
        assert sorted(ids) == sorted(self.members[cid])
        self.members[cid] = list(ids)
        self.calls.append(("order", cid))

    sections_store = None

    def _secs(self):
        if self.sections_store is None:
            self.sections_store = {}
        return self.sections_store

    def sections(self, scope, lib=None):
        return [x for x in self._secs().values() if x["scope"] == scope and (scope == "home" or x.get("library_id") == lib)]

    def create_section(self, body):
        self.n += 1
        sid = f"r{self.n}"
        self._secs()[sid] = {"id": sid, **body}
        return self._secs()[sid]

    def update_section(self, sid, body):
        self._secs()[sid].update(body)
        self.calls.append(("row", sid, tuple(sorted(body))))

    def delete_section(self, sid):
        self._secs().pop(sid, None)

    def delete_collection_rows_first(self, cid):
        return [x for x in self._secs().values() if x["config"]["library_collection_id"] == cid]

    def import_collection(self, kind, body):
        col = self.create_collection({k: v for k, v in body.items() if k != "slug"})
        col.update(kind=kind, item_count=12, visibility="visible")
        return col


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DATA", tmp_path)


def run(silo, cols, rows=ROWS, dry=False):
    log = []
    counts = collections.sync({"collections": cols}, silo, rows, dry, log.append)
    return counts, log


def test_pick_sorts_filters_and_limits():
    got = collections.pick(most_watched(), ROWS)
    assert [r["content_id"] for r in got] == ["b", "d", "a"]
    assert [r["content_id"] for r in collections.pick(most_watched(applies="series"), ROWS)] == ["b", "a"]
    assert [r["content_id"] for r in collections.pick(most_watched(libraries=["films"]), ROWS)] == ["d"]
    assert [r["content_id"] for r in collections.pick(most_watched(limit=1), ROWS)] == ["b"]
    assert [r["content_id"] for r in collections.pick(most_watched(sort={"field": "tracearr.rank", "dir": "desc"}), ROWS)] == ["a", "d", "b"]
    assert collections.pick(most_watched(conditions=[]), ROWS) == []  # no rules: never matches everything


def test_missing_sort_values_go_last():
    col = most_watched(conditions=[{"field": "silo.title", "op": "exists"}])
    assert [r["content_id"] for r in collections.pick(col, ROWS)] == ["b", "d", "a", "c"]


def test_create_then_keep_in_step():
    silo = FakeSilo()
    counts, _ = run(silo, [most_watched()])
    assert counts["created"] == 1
    (sid, col), = silo.cols.items()
    assert col["slug"] == "placarrd-mw"
    assert silo.members[sid] == ["b", "d", "a"]
    assert sorted(col["library_ids"]) == ["films", "tv"]
    assert collections.load_state()["mw"]["count"] == 3

    counts, _ = run(silo, [most_watched()])
    assert counts["unchanged"] == 1 and counts["updated"] == 0

    rows = [r for r in ROWS if r["content_id"] != "d"] + [row("e", "Echo", **{"tracearr.rank": 0})]
    counts, _ = run(silo, [most_watched(name="Top of the server")], rows)
    assert counts["updated"] == 1
    assert silo.members[sid] == ["e", "b", "a"]
    assert silo.cols[sid]["title"] == "Top of the server"


def test_switching_off_or_deleting_removes_only_ours():
    silo = FakeSilo()
    silo.cols["theirs"] = {"id": "theirs", "title": "Hand picked", "management_source": ""}
    silo.members["theirs"] = ["x"]
    run(silo, [most_watched()])
    assert len(silo.cols) == 2
    run(silo, [most_watched(enabled=False)])
    assert list(silo.cols) == ["theirs"]
    run(silo, [most_watched()])
    run(silo, [])
    assert list(silo.cols) == ["theirs"]
    assert collections.load_state() == {}


def test_in_use_collection_is_hidden_instead():
    silo = FakeSilo()
    run(silo, [most_watched()])
    sid = next(iter(silo.cols))
    silo.in_use.add(sid)
    _, log = run(silo, [])
    assert silo.cols[sid]["visibility"] == "hidden"
    assert any("still uses it" in line for line in log)


def test_empty_collection_is_not_created_and_hidden_later():
    silo = FakeSilo()
    nothing = most_watched(conditions=[{"field": "tracearr.rank", "op": "gt", "value": "99"}])
    run(silo, [nothing])
    assert silo.cols == {}
    run(silo, [most_watched()])
    run(silo, [nothing])
    (sid, col), = silo.cols.items()
    assert col["visibility"] == "hidden" and silo.members[sid] == []


def test_dry_run_changes_nothing():
    silo = FakeSilo()
    _, log = run(silo, [most_watched()], dry=True)
    assert silo.cols == {} and any("would hold 3" in line for line in log)
    assert collections.load_state() == {}


def test_list_collections_are_imported_once_and_reimported_on_change():
    silo = FakeSilo()
    trending = {"id": "tr", "name": "Trending", "kind": "list", "list": {"provider": "tmdb", "preset": "trending"}}
    run(silo, [trending])
    (sid, col), = silo.cols.items()
    assert col["kind"] == "tmdb" and col["preset"] == "trending" and col["slug"] == "placarrd-tr"
    run(silo, [{**trending, "name": "Trending now"}])
    assert list(silo.cols) == [sid] and silo.cols[sid]["title"] == "Trending now"
    run(silo, [{**trending, "list": {"provider": "tmdb", "preset": "popular", "media_type": "movie"}}])
    assert sid not in silo.cols and len(silo.cols) == 1


def test_list_without_link_reports_an_error():
    silo = FakeSilo()
    counts, log = run(silo, [{"id": "l", "name": "Mine", "kind": "list", "list": {"provider": "mdblist", "url": ""}}])
    assert counts["failed"] == 1 and silo.cols == {}
    assert "link" in collections.load_state()["l"]["error"]


def test_starters_are_valid():
    for s in collections.starters():
        c = collections.normalise({**s, "id": "x"})
        assert c["name"] and c["kind"] in ("rules", "list")
        if c["kind"] == "rules":
            assert c["conditions"] and all(x["field"] for x in c["conditions"])


def test_config_validation(tmp_path):
    from fastapi.testclient import TestClient
    from app import main
    main._cache.clear()
    client = TestClient(main.app)
    cfg = client.get("/api/config").json()
    assert cfg["collections"] == []
    cfg["collections"] = [most_watched(limit="lots")]
    got = client.put("/api/config", json=cfg).json()["collections"][0]
    assert got["limit"] == 50 and got["kind"] == "rules" and got["show_in_tab"] is True
    cfg["collections"] = [most_watched(), most_watched()]
    assert client.put("/api/config", json=cfg).status_code == 400
    cfg["collections"] = "x"
    assert client.put("/api/config", json=cfg).status_code == 400
    assert len(client.get("/api/collections/starters").json()) > 10


def test_collection_api():
    from fastapi.testclient import TestClient
    from app import main
    main._cache.clear()
    client = TestClient(main.app)
    r = client.post("/api/collections", json={"name": "Leaving soon", "conditions": [{"field": "maintainerr.delete_in", "op": "exists"}]})
    assert r.status_code == 201
    cid = r.json()["id"]
    assert client.get("/api/collections").json()[0]["name"] == "Leaving soon"
    assert client.put(f"/api/collections/{cid}", json={"limit": 5}).json()["limit"] == 5
    assert client.get(f"/api/collections/{cid}").json()["conditions"][0]["field"] == "maintainerr.delete_in"
    assert client.get("/api/collections/starters").status_code == 200
    assert client.get("/api/collections/status").json() == {}
    assert client.post("/api/collections", json={"id": cid}).status_code == 409
    assert client.delete(f"/api/collections/{cid}").json() == {"ok": True}
    assert client.get(f"/api/collections/{cid}").status_code == 404


def test_rows_on_home_and_library_pages():
    silo = FakeSilo()
    col = most_watched(rows={"home": True, "library_pages": True, "hero": True, "size": 12})
    run(silo, [col])
    sid = next(iter(silo.cols))
    rows = silo.sections_store
    assert sorted((r["scope"], r.get("library_id")) for r in rows.values()) == [("home", None), ("library", "films"), ("library", "tv")]
    assert all(r["config"] == {"library_collection_id": sid} and r["item_limit"] == 12 and r["featured"] and r["enabled"] for r in rows.values())
    # second run: nothing to change
    silo.calls.clear()
    run(silo, [col])
    assert not [c for c in silo.calls if c[0] == "row"] and len(rows) == 3
    # a row deleted in Silo comes back; dropping library pages removes those rows
    home = next(k for k, r in rows.items() if r["scope"] == "home")
    del rows[home]
    run(silo, [most_watched(rows={"home": True})])
    assert [r["scope"] for r in rows.values()] == ["home"] and not next(iter(rows.values()))["featured"]
    # deleting the collection takes its rows first, so Silo lets it go
    run(silo, [])
    assert rows == {} and silo.cols == {}


def test_window_switches_rows_off_and_hides(monkeypatch):
    from datetime import date
    assert collections.active(collections.normalise({"window": {"mode": "dates", "ranges": [{"start": "01-12", "end": "31-12"}]}}), date(2026, 12, 18))
    assert collections.active(collections.normalise({"window": {"mode": "dates", "ranges": [{"start": "20-12", "end": "05-01"}]}}), date(2027, 1, 2))
    assert not collections.active(collections.normalise({"window": {"mode": "dates", "ranges": [{"start": "20-12", "end": "05-01"}]}}), date(2026, 12, 18))
    assert collections.active(collections.normalise({"window": {"mode": "weekdays", "days": [4]}}), date(2026, 12, 18))  # a Friday
    assert collections.normalise({"window": {"mode": "dates", "ranges": [{"start": "31-02", "end": "x"}]}})["window"]["ranges"] == []
    silo = FakeSilo()
    col = most_watched(rows={"home": True}, window={"mode": "weekdays", "days": [0]})
    monkeypatch.setattr(collections, "active", lambda c, today: False)
    run(silo, [col])
    (sid, c), = silo.cols.items()
    (row,) = silo.sections_store.values()
    assert c["visibility"] == "hidden" and row["enabled"] is False
    monkeypatch.setattr(collections, "active", lambda c, today: True)
    run(silo, [col])
    assert c["visibility"] == "visible" and row["enabled"] is True


def test_list_refresh_hours():
    assert collections.every_hours({"hours": "6"}) == 6
    assert collections.every_hours({"schedule": "hourly"}) == 1 and collections.every_hours({"schedule": "weekly"}) == 168
    assert collections.every_hours({}) == 24 and collections.every_hours({"hours": 0}) == 1 and collections.every_hours({"hours": 9999}) == 720
    assert collections.cron_for(1) == "0 * * * *" and collections.cron_for(3) == "0 */3 * * *"
    assert collections.cron_for(24) == "0 3 * * *" and collections.cron_for(168) == "0 3 * * 1" and collections.cron_for(72) == "0 3 */3 * *"


def test_changing_how_often_silo_syncs_a_list_is_patched_not_reimported():
    silo = FakeSilo()
    trending = {"id": "tr", "name": "Trending", "kind": "list", "list": {"provider": "tmdb", "preset": "trending"}}
    run(silo, [trending])
    (sid, col), = silo.cols.items()
    assert col["sync_schedule"] == "0 3 * * *"
    run(silo, [{**trending, "list": {"provider": "tmdb", "preset": "trending", "hours": 6}}])
    assert list(silo.cols) == [sid] and silo.cols[sid]["sync_schedule"] == "0 */6 * * *"


def test_lists_signed_with_the_old_named_schedule_are_not_reimported():
    silo = FakeSilo()
    trending = {"id": "tr", "name": "Trending", "kind": "list", "list": {"provider": "tmdb", "preset": "trending"}}
    run(silo, [trending])
    (sid, _), = silo.cols.items()
    st = collections.load_state()
    st["tr"]["sig"] = collections._signature(collections.normalise({**trending, "list": {**trending["list"], "schedule": "weekly"}}), legacy=True)
    collections.save_state(st)
    run(silo, [{**trending, "list": {**trending["list"], "schedule": "weekly"}}])
    assert list(silo.cols) == [sid]


def test_titles_are_added_with_a_position():
    from app.clients import Silo
    sent = []

    class R:
        ok, status_code, content, headers = True, 204, b"", {}

    s = Silo("http://silo", "k")
    s.s.request = lambda method, url, **kw: sent.append((method, url, kw.get("json"), kw.get("files"))) or R()
    s.add_member("7", "movie-tmdb-1", 3)
    s.set_collection_poster("7", b"\xff\xd8jpeg")
    assert sent[0][0] == "PUT" and sent[0][2] == {"position": 3}
    assert sent[1][1].endswith("/api/v2/admin/collections/7/poster") and sent[1][3]["image"][2] == "image/jpeg"


def test_collections_get_a_generated_poster_once_and_again_on_rename():
    silo = FakeSilo()
    col = most_watched()
    run(silo, [col])
    (sid, _), = silo.cols.items()
    assert sid in silo.posters and silo.calls.count(("poster", sid)) == 1
    run(silo, [col])
    assert silo.calls.count(("poster", sid)) == 1  # unchanged: not sent again
    run(silo, [{**col, "name": "Watched a lot"}])
    assert silo.calls.count(("poster", sid)) == 2
    run(silo, [{**col, "name": "Watched a lot", "poster": "silo"}])
    assert sid not in silo.posters and ("clear poster", sid) in silo.calls


def test_uploaded_posters_are_used_and_cropped(tmp_path):
    import io
    from PIL import Image
    from app import posters
    buf = io.BytesIO()
    Image.new("RGB", (1600, 900), (200, 30, 30)).save(buf, "PNG")
    posters.save_custom("mw", buf.getvalue())
    im = Image.open(io.BytesIO(posters.custom("mw")))
    assert im.size == (1000, 1500)
    silo = FakeSilo()
    run(silo, [{**most_watched(), "poster": "custom"}])
    (sid, _), = silo.cols.items()
    assert silo.posters[sid] == posters.custom("mw")
    with pytest.raises(ValueError):
        posters.save_custom("mw", b"not an image")


def test_poster_endpoints():
    import io
    from fastapi.testclient import TestClient
    from PIL import Image
    from app import main
    c = TestClient(main.app)
    r = c.get("/api/collections/new1/poster?kind=auto&name=Christmas")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert c.get("/api/collections/new1/poster?kind=custom").status_code == 404
    buf = io.BytesIO()
    Image.new("RGB", (500, 750)).save(buf, "PNG")
    assert c.put("/api/collections/new1/poster", files={"image": ("p.png", buf.getvalue(), "image/png")}).json()["ok"]
    assert c.get("/api/collections/new1/poster?kind=custom").status_code == 200
    assert c.put("/api/collections/new1/poster", files={"image": ("p.txt", b"hello", "text/plain")}).status_code == 400
    assert c.get("/api/collections/new1/poster/info").json()["uploaded"] is True
    c.delete("/api/collections/new1/poster")
    assert c.get("/api/collections/new1/poster?kind=custom").status_code == 404


def test_collections_are_found_again_by_their_marker_not_recreated():
    silo = FakeSilo()
    run(silo, [most_watched()])
    run(silo, [most_watched(name="Renamed")])
    assert len(silo.cols) == 1 and next(iter(silo.cols.values()))["title"] == "Renamed"


def test_a_collection_made_before_the_marker_is_recognised_by_its_noted_id():
    silo = FakeSilo()
    silo.cols["old"] = {"id": "old", "title": "Most watched", "slug": "most-watched"}
    silo.members["old"] = []
    collections.save_state({"mw": {"silo_id": "old"}})
    run(silo, [most_watched()])
    assert list(silo.cols) == ["old"] and silo.cols["old"]["slug"] == "placarrd-mw"


def test_a_same_name_collection_is_reported_not_taken_over_until_asked():
    silo = FakeSilo()
    silo.cols["theirs"] = {"id": "theirs", "title": "Most watched", "slug": "most-watched", "item_count": 0}
    silo.members["theirs"] = ["x1"]
    counts, log = run(silo, [most_watched()])
    st = collections.load_state()["mw"]
    assert counts["failed"] == 1 and st["conflict"]["silo_id"] == "theirs" and "already has a collection" in st["error"]
    assert silo.members["theirs"] == ["x1"] and "slug" not in [k for c in silo.calls if c[0] == "update" for k in c[2]]
    counts, log = run(silo, [most_watched(adopt="theirs")])  # the user said use it
    assert counts["failed"] == 0 and list(silo.cols) == ["theirs"] and silo.cols["theirs"]["slug"] == "placarrd-mw"
    assert "x1" not in silo.members["theirs"] and "conflict" not in collections.load_state()["mw"]
    assert any("now using Silo's existing collection" in m for m in log)


def test_marked_collections_whose_key_is_gone_are_removed():
    silo = FakeSilo()
    silo.cols["gone"] = {"id": "gone", "title": "Old thing", "slug": "placarrd-zz"}
    silo.members["gone"] = []
    silo.cols["user"] = {"id": "user", "title": "Mine", "slug": "mine"}
    silo.members["user"] = []
    run(silo, [most_watched()])
    assert "gone" not in silo.cols and "user" in silo.cols
