"""Runs end to end with a fake Silo and injected failures."""
import io
import json
import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import engine, sources, store  # noqa: E402
from app.designs import default_overlays  # noqa: E402


def jpeg(color=(30, 40, 50)):
    b = io.BytesIO()
    Image.new("RGB", (500, 750), color).save(b, "JPEG")
    return b.getvalue()


class FakeSilo:
    def __init__(self, items):
        self.items = items
        self.uploads = {}
        self.fail_upload = set()
        self.fail_download = set()

    def list_items(self, kind, library_id=None, **kw):
        return [i for i in self.items if i.get("_kind", "series") == kind]

    def download(self, url):
        cid = url.split("/")[-1]
        if cid in self.fail_download:
            raise RuntimeError("HTTP 500")
        return jpeg()

    def upload_poster(self, cid, data):
        if cid in self.fail_upload:
            raise RuntimeError("HTTP 413")
        Image.open(io.BytesIO(data)).verify()
        self.uploads[cid] = data


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DATA", tmp_path)
    items = [
        {"content_id": "a", "title": "A", "tmdb_id": 1, "poster_url": "/p/a"},
        {"content_id": "b", "title": "B", "tmdb_id": 2, "poster_url": "/p/b"},
        {"content_id": "c", "title": "C", "tmdb_id": 3, "poster_url": None},   # no poster in Silo
        {"title": "No id at all"},                                            # malformed row
        {"content_id": "d", "title": "D"},                                    # no provider ids
        {"content_id": "m", "title": "Film", "tmdb_id": 1, "poster_url": "/p/m", "_kind": "movie"},  # same tmdb id, other kind
    ]
    silo = FakeSilo(items)
    monkeypatch.setattr(engine, "silo_client", lambda cfg: silo)
    data = {"tmdb_id": {"1": {"tracearr.rank": 1, "tracearr.viewers": 5}, "2": {"tracearr.rank": 2, "tracearr.viewers": 3},
                        "3": {"tracearr.rank": 3, "tracearr.viewers": 4}}}

    def gather(settings, tz):
        idx = sources.Index()
        for k, v in data["tmdb_id"].items():
            idx.add({"tmdb_id": k}, v, "series")
        return {"tracearr": idx}, {}
    monkeypatch.setattr(engine, "gather", gather)
    cfg = store.load_config()
    store.save_config(cfg)
    return silo, data


def run(**kw):
    engine.run(**kw)
    return dict(engine.RUN["summary"])


def test_full_cycle(env):
    silo, data = env
    s = run()
    assert set(silo.uploads) == {"a", "b"}, engine.RUN["log"]
    assert s["applied"] == 2 and s["skipped"] == 1 and s["failed"] == 0
    assert (store.DATA / "originals" / "a.jpg").exists()
    # nothing changed: nothing uploaded
    silo.uploads.clear()
    assert run()["unchanged"] == 2 and not silo.uploads
    # the label text changes: re-render from the clean original, not from the overlaid poster
    data["tmdb_id"]["1"]["tracearr.rank"] = 4
    assert run()["applied"] == 1 and set(silo.uploads) == {"a"}
    # a title stops matching: original goes back
    data["tmdb_id"].pop("2")
    silo.uploads.clear()
    s = run()
    assert s["restored"] == 1 and silo.uploads["b"] == (store.DATA / "originals" / "b.jpg").read_bytes()
    assert "b" not in store.load_state()


def test_failures_are_retried(env):
    silo, _ = env
    silo.fail_upload = {"a"}
    s = run()
    assert s["failed"] == 1 and "a" not in store.load_state() and "b" in store.load_state()
    silo.fail_upload = set()
    assert run()["applied"] == 1 and "a" in store.load_state()


def test_download_failure(env):
    silo, _ = env
    silo.fail_download = {"b"}
    s = run()
    assert s["failed"] == 1 and not (store.DATA / "originals" / "b.jpg").exists()


def test_dry_run_uploads_nothing(env):
    silo, _ = env
    run(dry=True)
    assert not silo.uploads and not store.load_state()
    assert (store.DATA / "previews" / "a.jpg").exists()


def test_design_change_rerenders(env):
    silo, _ = env
    run()
    cfg = store.load_config()
    for ov in cfg["overlays"]:
        for l in ov["layers"]:
            if l["type"] == "rect":
                l["fill"] = "#123456"
    store.save_config(cfg)
    silo.uploads.clear()
    assert run()["applied"] == 2


def test_overlay_deleted_restores(env):
    silo, _ = env
    run()
    cfg = store.load_config()
    cfg["overlays"] = [o for o in cfg["overlays"] if not o["name"].startswith(("Trending on the server", "People watched"))]
    store.save_config(cfg)
    assert run()["restored"] == 2


def test_missing_backup_is_not_double_overlaid(env):
    silo, data = env
    run()
    (store.DATA / "originals" / "a.jpg").unlink()
    data["tmdb_id"]["1"]["tracearr.rank"] = 7
    silo.uploads.clear()
    s = run()
    assert s["skipped"] >= 1 and "a" not in silo.uploads


def test_restore_all(env):
    silo, _ = env
    run()
    silo.uploads.clear()
    engine.restore_all()
    assert set(silo.uploads) == {"a", "b"} and store.load_state() == {}


def test_silo_down(env, monkeypatch):
    def broken(cfg):
        raise RuntimeError("connection refused")
    monkeypatch.setattr(engine, "silo_client", broken)
    run()
    assert any("connection refused" in l for l in engine.RUN["log"])
    assert engine.RUN["running"] is False


def test_config_round_trip_masks_secrets(env):
    cfg = store.load_config()
    cfg["silo"]["api_key"] = "secret-silo"
    cfg["sources"]["tmdb"]["api_key"] = "secret-tmdb"
    store.save_config(cfg)
    pub = store.public_config()
    assert pub["silo"]["api_key"] == store.SECRET_MASK and pub["sources"]["tmdb"]["api_key"] == store.SECRET_MASK
    store.save_config(pub)  # the UI sends the masked values back
    again = store.load_config()
    assert again["silo"]["api_key"] == "secret-silo" and again["sources"]["tmdb"]["api_key"] == "secret-tmdb"
    raw = json.loads((store.DATA / "config.json").read_text())
    assert raw["silo"]["api_key"] == "secret-silo"


def test_corrupt_config_and_state(env):
    (store.DATA / "config.json").write_text("{not json")
    (store.DATA / "state.json").write_text("[]garbage")
    cfg = store.load_config()
    assert cfg["overlays"] and isinstance(store.load_state(), dict)


def test_gives_up_when_silo_dies(env, monkeypatch):
    silo, data = env
    for i in range(200):
        silo.items.append({"content_id": f"x{i}", "title": f"X{i}", "tmdb_id": 1000 + i, "poster_url": f"/p/x{i}"})
        data["tmdb_id"][str(1000 + i)] = {"tracearr.rank": 1, "tracearr.viewers": 9}
    silo.fail_upload = {f"x{i}" for i in range(200)} | {"a", "b"}
    s = run()
    assert s["failed"] < 60 and s.get("not tried", 0) > 100
    assert any("Stopping" in l for l in engine.RUN["log"])


def test_schedule_due():
    from datetime import date, datetime as dt
    d = lambda h, m: dt(2026, 12, 18, h, m)
    sch = {"enabled": True, "time": "04:30", "every_hours": 6, "armed": True}
    assert engine.due(d(4, 30), 1000, {**sch, "armed": False}, None, 999) is None  # never before a first manual apply
    assert engine.due(d(4, 30), 1000, sch, None, 999) == "daily"
    assert engine.due(d(4, 33), 1000, sch, None, 999) == "daily"           # a few minutes late still counts
    assert engine.due(d(4, 40), 1000, sch, None, 999) is None              # but not long after
    assert engine.due(d(4, 31), 1000, sch, date(2026, 12, 18), 999) is None  # once a day
    assert engine.due(d(4, 29), 1000, sch, None, 999) is None
    assert engine.due(d(12, 0), 6 * 3600 + 10, sch, None, 0) == "interval"
    assert engine.due(d(12, 0), 100, {**sch, "every_hours": 0}, None, 0) is None
    assert engine.due(d(4, 30), 1000, {**sch, "enabled": False}, None, 0) is None
    assert engine.due(d(4, 30), 1000, {**sch, "time": "nonsense"}, None, 999) is None
    assert engine.due(d(4, 5), 1000, {**sch, "time": "4:05"}, None, 999) == "daily"


def test_expired_poster_link_is_refreshed():
    from app.clients import Silo
    calls = []

    class S(Silo):
        def download(self, path):
            calls.append(path)
            if "old" in path:
                raise RuntimeError("HTTP 403")
            return b"img"

        def fresh_poster_url(self, cid):
            return "/art/new"
    s = S("http://x", "k")
    assert s.download_poster("c1", "/art/old") == b"img" and calls == ["/art/old", "/art/new"]


def test_never_backs_up_an_overlaid_poster(env, monkeypatch):
    from app.render import has_marker, render_to_jpeg
    silo, _ = env
    overlaid = render_to_jpeg(jpeg(), [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 100, "fill": "#f00"}], {})
    assert has_marker(overlaid) and not has_marker(jpeg())
    monkeypatch.setattr(silo, "download", lambda url: overlaid)   # Silo already shows one of our posters
    s = run()
    assert s["skipped"] >= 2 and not silo.uploads
    assert not (store.DATA / "originals" / "a.jpg").exists()
    assert any("already has a Placarrd overlay" in l for l in engine.RUN["log"])


def test_kind_run_only_touches_that_kind(env, monkeypatch):
    silo, _ = env
    placed = []
    monkeypatch.setattr(engine.placeholders, "sync", lambda *a, **k: placed.append(1))
    monkeypatch.setattr(engine, "_collections", lambda *a, **k: placed.append(2))
    run(kind="movie")
    assert not silo.uploads and not placed  # no movie matches; placeholders and collections wait for a full run
    assert engine.RUN["scope"] == "Movies overlays"
    run(kind="series")
    assert set(silo.uploads) == {"a", "b"} and not placed
    run()
    assert placed  # a full run still does both


def test_overlay_run_only_touches_its_titles(env):
    silo, data = env
    cfg = store.load_config()
    base = next(o for o in cfg["overlays"] if o["layers"])
    only_a = "only-a"
    cfg["overlays"].append({**base, "id": only_a, "name": "Only A", "slot": "Elsewhere", "applies": "both", "match": "all",
                            "conditions": [{"field": "tracearr.rank", "op": "eq", "value": "1"}]})
    store.save_config(cfg)
    run(overlay_id=only_a)
    assert set(silo.uploads) == {"a"}, engine.RUN["log"]
    assert "b" not in store.load_state()
    # a title that stops matching gets its original back from an overlay run too
    run()
    data["tmdb_id"].pop("1")
    silo.uploads.clear()
    s = run(overlay_id=only_a)
    assert set(silo.uploads) == {"a"} and s["restored"] + s["applied"] == 1, engine.RUN["log"]


def test_overlay_run_with_unknown_id(env):
    silo, _ = env
    run(overlay_id="nope")
    assert not silo.uploads and "no longer exists" in engine.RUN["log"][-1]


def test_pace():
    r = {"running": True, "progress": [50, 200], "progress_since": 1000.0, "started": 900.0}
    assert engine.pace(r, now=1100.0) == (25, 300)
    assert engine.pace({**r, "progress": [1, 200]}, now=1100.0) == (0, None)  # too early to say
    assert engine.pace({**r, "running": False}, now=1100.0) == (25, None)
    assert engine.pace({"progress": [0, 0]}) == (None, None)


def test_restore_all_counts_as_it_goes(env, monkeypatch):
    silo, _ = env
    run()
    seen = []
    real = silo.upload_poster
    monkeypatch.setattr(silo, "upload_poster", lambda cid, data: (seen.append((dict(engine.RUN["summary"]), list(engine.RUN["progress"]))), real(cid, data)))
    engine.restore_all()
    assert engine.RUN["summary"]["restored"] == 2 and engine.RUN["progress"] == [2, 2]
    assert seen[1][0]["restored"] == 1 and seen[1][1] == [1, 2]  # live, not only at the end


def small_jpeg():
    b = io.BytesIO()
    Image.new("RGB", (300, 450), (30, 40, 50)).save(b, "JPEG")
    return b.getvalue()


def test_backups_are_full_size(env, monkeypatch):
    silo, _ = env
    monkeypatch.setattr(silo, "download", lambda url: small_jpeg(), raising=False)  # the card-size copy
    silo.original_poster = lambda cid: jpeg()
    run()
    assert Image.open(store.DATA / "originals" / "a.jpg").size == (500, 750)


def test_small_backup_is_replaced_from_silo(env):
    silo, data = env
    run()
    (store.DATA / "originals" / "a.jpg").write_bytes(small_jpeg())  # left by an older version
    silo.original_poster = lambda cid: silo.uploads.get(cid) or jpeg()
    data["tmdb_id"]["1"]["tracearr.rank"] = 4
    s = run()  # Silo still shows our overlay: nothing clean to back up, so the title waits
    assert s["skipped"] == 2  # a, and c that has no poster
    assert Image.open(store.DATA / "originals" / "a.jpg").size == (300, 450)
    assert any("thumbnail" in l for l in engine.RUN["log"])
    silo.uploads["a"] = jpeg((90, 10, 10))  # the poster is picked again in Silo
    s = run()
    assert s["applied"] == 1 and Image.open(store.DATA / "originals" / "a.jpg").size == (500, 750)


def test_tiny_poster_on_silo_is_not_overlaid(env):
    silo, _ = env
    silo.original_poster = lambda cid: small_jpeg()
    s = run()
    assert s["skipped"] >= 2 and not silo.uploads and not (store.DATA / "originals" / "a.jpg").exists()


def test_small_backup_never_replaces_a_poster_picked_in_silo(env):
    silo, _ = env
    run()
    (store.DATA / "originals" / "a.jpg").write_bytes(small_jpeg())
    silo.uploads["a"] = jpeg((90, 10, 10))  # picked again in Silo, no overlay
    silo.original_poster = lambda cid: silo.uploads[cid]
    picked = silo.uploads["a"]
    engine.restore_all()
    assert silo.uploads["a"] == picked and store.load_state() == {}
    # while Silo still shows the overlay, even the small backup is better
    run()
    (store.DATA / "originals" / "b.jpg").write_bytes(small_jpeg())
    engine.restore_all()
    assert Image.open(io.BytesIO(silo.uploads["b"])).size == (300, 450)


class Providers:
    """Silo's provider poster list: applying one makes it the item's poster."""
    def __init__(self, silo, good=True):
        self.silo, self.applied, self.good = silo, [], good
        silo.provider_posters = lambda cid: [{"original_url": "https://img/p1.jpg", "type": "poster", "provider_id": "tmdb"}]
        silo.apply_image = self.apply
        silo.original_poster = lambda cid: silo.uploads.get(cid) or jpeg()

    def apply(self, cid, image):
        self.applied.append((cid, image["original_url"]))
        self.silo.uploads[cid] = jpeg((10, 90, 10)) if self.good else small_jpeg()


def test_thumbnail_backup_recovers_from_providers(env):
    silo, data = env
    run()
    (store.DATA / "originals" / "a.jpg").write_bytes(small_jpeg())  # left by an older version
    p = Providers(silo)
    data["tmdb_id"]["1"]["tracearr.rank"] = 4
    s = run()
    assert p.applied == [("a", "https://img/p1.jpg")] and s["applied"] == 1, engine.RUN["log"]
    assert Image.open(store.DATA / "originals" / "a.jpg").size == (500, 750)
    from app.render import has_marker
    assert has_marker(silo.uploads["a"])  # the overlay went on top of the recovered poster


def test_overlaid_poster_without_backup_recovers(env):
    silo, _ = env
    run()
    (store.DATA / "originals" / "a.jpg").unlink()
    store.save_state({k: v for k, v in store.load_state().items() if k != "a"})  # backup and record lost
    p = Providers(silo)
    s = run()
    assert ("a", "https://img/p1.jpg") in p.applied and "a" in store.load_state() and s["failed"] == 0


def test_no_provider_poster_still_skips(env):
    silo, data = env
    run()
    (store.DATA / "originals" / "a.jpg").write_bytes(small_jpeg())
    Providers(silo, good=False)
    data["tmdb_id"]["1"]["tracearr.rank"] = 4
    s = run()
    assert s["skipped"] == 2 and Image.open(store.DATA / "originals" / "a.jpg").size == (300, 450)


def test_dry_run_never_changes_silo_poster(env):
    silo, data = env
    run()
    (store.DATA / "originals" / "a.jpg").write_bytes(small_jpeg())
    p = Providers(silo)
    data["tmdb_id"]["1"]["tracearr.rank"] = 4
    run(dry=True)
    assert not p.applied


def test_restore_puts_provider_poster_back_over_thumbnail(env):
    silo, _ = env
    run()
    (store.DATA / "originals" / "a.jpg").write_bytes(small_jpeg())
    p = Providers(silo)
    engine.restore_all()
    assert ("a", "https://img/p1.jpg") in p.applied and Image.open(io.BytesIO(silo.uploads["a"])).size == (500, 750)


def test_unchanged_title_with_thumbnail_backup_is_redone(env):
    silo, _ = env
    run()
    st = store.load_state()
    store.save_state({k: {kk: vv for kk, vv in v.items() if kk != "full"} for k, v in st.items()})  # from an older version
    (store.DATA / "originals" / "a.jpg").write_bytes(small_jpeg())
    p = Providers(silo)
    s = run()  # nothing about the overlays changed
    assert p.applied == [("a", "https://img/p1.jpg")] and s["applied"] == 1 and s["unchanged"] == 1
    assert all(v.get("full") for v in store.load_state().values())
    p.applied.clear()
    assert run()["unchanged"] == 2 and not p.applied


def test_provider_poster_is_downloaded_when_silo_cannot_apply(env):
    silo, data = env
    run()
    for c in ("a", "b"):
        (store.DATA / "originals" / f"{c}.jpg").write_bytes(small_jpeg())
    p = Providers(silo)
    calls = []

    def broken(cid, image):
        calls.append(cid)
        raise engine.ApiError("HTTP 500: Internal error — Failed to apply image", 500)
    silo.apply_image = broken
    silo.fetch_image = lambda image: jpeg((10, 10, 90))
    data["tmdb_id"]["1"]["tracearr.rank"] = 4
    data["tmdb_id"]["2"]["tracearr.rank"] = 5
    s = run()
    assert s["applied"] == 2 and len(calls) == 1, engine.RUN["log"]  # Silo's apply is tried once per run, not per title
    assert Image.open(store.DATA / "originals" / "b.jpg").size == (500, 750)
    assert sum("couldn't apply" in l for l in engine.RUN["log"]) == 1
    assert any("Failed to apply image" in l for l in engine.RUN["log"])


def test_cancel_stops_a_run(env, monkeypatch):
    silo, _ = env
    monkeypatch.setattr(engine, "WORKERS", 1)
    real = silo.upload_poster

    def upload(cid, data):  # cancel as the first poster goes up
        real(cid, data)
        assert engine.cancel()
    silo.upload_poster = upload
    s = run()
    assert len(silo.uploads) == 1 and s["not tried"] >= 1 and "Cancelled" in "\n".join(engine.RUN["log"])
    assert len(store.load_state()) == 1  # what was done is kept
    silo.upload_poster = real
    assert not engine.cancel()  # nothing running
    run()
    assert set(silo.uploads) == {"a", "b"}  # the next run carries on


def test_provider_image_urls():
    from app.clients import provider_image_url as f
    assert f("tmdb://poster/abc.jpg") == "https://image.tmdb.org/t/p/original/abc.jpg"
    assert f("/abc.jpg") == "https://image.tmdb.org/t/p/original/abc.jpg"
    assert f("https://image.tmdb.org/t/p/w500/abc.jpg") == "https://image.tmdb.org/t/p/original/abc.jpg"
    assert f("tvdb://banners/posters/1.jpg") == "https://artworks.thetvdb.com/banners/posters/1.jpg"
    assert f("upload://abc") == "" and f("file:///m/poster.jpg") == "" and f(None) == ""


def test_fetch_image_prefers_provider_original(monkeypatch):
    from app.clients import Silo
    s = Silo("http://silo", "k")
    got = []

    def download(u):
        got.append(u)
        return small_jpeg() if "w342" in u else jpeg()
    monkeypatch.setattr(s, "download", download)
    data = s.fetch_image({"original_url": "tmdb://poster/abc.jpg", "url": "/art/x.jpg?w342"})
    assert got == ["https://image.tmdb.org/t/p/original/abc.jpg"] and Image.open(io.BytesIO(data)).size[0] == 500
    got.clear()
    monkeypatch.setattr(s, "download", lambda u: (got.append(u), (_ for _ in ()).throw(RuntimeError("404")) if "original" in u else small_jpeg())[1])
    data = s.fetch_image({"original_url": "tmdb://poster/abc.jpg", "url": "/art/x.jpg?w342"})
    assert len(got) == 2 and Image.open(io.BytesIO(data)).size[0] == 300  # the widest it could get
