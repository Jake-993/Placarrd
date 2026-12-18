"""Sonarr/Radarr webhooks: only the title in the event is refreshed, and only when it should be."""
import io
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import engine, main, placeholders as ph, sources, store, webhooks  # noqa: E402


def jpeg():
    b = io.BytesIO()
    Image.new("RGB", (500, 750), (30, 40, 50)).save(b, "JPEG")
    return b.getvalue()


class FakeSilo:
    def __init__(self, items):
        self.items = items
        self.uploads, self.listed, self.got = {}, 0, []

    def list_items(self, kind, library_id=None, **kw):
        self.listed += 1
        return [i for i in self.items if i["_kind"] == kind]

    def get_item(self, cid):
        self.got.append(cid)
        return next((i for i in self.items if i["content_id"] == cid), None)

    def download(self, url):
        return jpeg()

    def upload_poster(self, cid, data):
        self.uploads[cid] = data


TAG = {"id": "t1", "name": "4K", "enabled": True, "slot": "Main", "applies": "movie", "match": "all",
       "conditions": [{"field": "radarr.resolution", "op": "gte", "value": 2160}],
       "layers": [{"id": "l1", "type": "rect", "x": 0, "y": 0, "w": 100, "h": 100, "fill": "#ff0000"}]}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DATA", tmp_path / "data")
    webhooks._jobs.clear()
    webhooks.EVENTS.clear()
    engine.LAST["indexes"] = None
    items = [
        {"content_id": "m1", "_kind": "movie", "title": "Saltmarsh", "tmdb_id": 501, "poster_url": "/p/m1"},
        {"content_id": "m2", "_kind": "movie", "title": "Orchard", "tmdb_id": 502, "poster_url": "/p/m2"},
        {"content_id": "s1", "_kind": "series", "title": "Northline", "tvdb_id": 701, "poster_url": "/p/s1"},
    ]
    silo = FakeSilo(items)
    monkeypatch.setattr(engine, "silo_client", lambda cfg: silo)
    arr = {"movie": {}, "calls": []}

    def fake_radarr(c, clock, movie_id=None):
        arr["calls"].append(("radarr", movie_id))
        idx = sources.Index()
        for tmdb, f in arr["movie"].items():
            idx.add({"tmdb_id": tmdb}, f, "movie")
        return idx

    def fake_sonarr(c, clock, tags_only=False, series_id=None):
        arr["calls"].append(("sonarr", series_id))
        return sources.Index()
    monkeypatch.setattr(webhooks, "fetch_radarr", fake_radarr)
    monkeypatch.setattr(webhooks, "fetch_sonarr", fake_sonarr)
    cfg = store.load_config()
    cfg["overlays"] = [TAG]
    cfg["schedule"]["armed"] = True
    cfg["silo"]["url"] = "http://silo"
    cfg["sources"]["radarr"].update(enabled=True, url="http://radarr", api_key="k")
    cfg["sources"]["sonarr"].update(enabled=True, url="http://sonarr", api_key="k")
    store.save_config(cfg)
    monkeypatch.setattr(main, "_cache", {})
    return silo, arr, TestClient(main.app)


def radarr_event(event="Download", tmdb=501, mid=1, title="Saltmarsh"):
    return {"eventType": event, "movie": {"id": mid, "title": title, "year": 2024, "tmdbId": tmdb}, "isUpgrade": False}


def send(client, app, body, token=None):
    token = webhooks.ensure_token() if token is None else token
    return client.post(f"/api/webhook/{app}?token={token}", json=body)


def run_all():
    return webhooks.process_due(now=10 ** 12)


def test_token_required(env):
    silo, arr, client = env
    assert send(client, "radarr", radarr_event(), token="nope").status_code == 401
    assert client.post("/api/webhook/radarr", json=radarr_event()).status_code == 401
    assert send(client, "lidarr", radarr_event()).status_code == 404
    assert not webhooks._jobs


def test_token_survives_saves_and_can_be_replaced(env):
    silo, arr, client = env
    tok = webhooks.ensure_token()
    cfg = client.get("/api/config").json()
    cfg["webhooks"]["token"] = "something-else"  # a stale tab can't change it
    client.put("/api/config", json=cfg)
    assert webhooks.ensure_token() == tok
    new = client.post("/api/webhooks/token").json()["token"]
    assert new != tok and webhooks.token_ok(new) and not webhooks.token_ok(tok)


def test_basic_auth_doesnt_block_webhooks(env, monkeypatch):
    silo, arr, client = env
    monkeypatch.setenv("PLACARRD_PASSWORD", "pw")
    assert client.get("/api/config").status_code == 401
    assert send(client, "radarr", {"eventType": "Test"}).status_code == 200


def test_test_event_is_shown(env):
    silo, arr, client = env
    r = send(client, "sonarr", {"eventType": "Test", "series": {"id": 1, "title": "Test Title", "tvdbId": 1234}})
    assert r.json()["action"] == "test" and not webhooks._jobs
    ev = client.get("/api/webhooks").json()["events"]
    assert ev[0]["app"] == "sonarr" and "working" in ev[0]["status"]


def test_grab_is_ignored(env):
    silo, arr, client = env
    assert send(client, "radarr", radarr_event("Grab")).json()["action"] == "ignored"
    assert not webhooks._jobs


def test_import_refreshes_only_that_title(env):
    silo, arr, client = env
    arr["movie"] = {"501": {"radarr.resolution": 2160}, "502": {"radarr.resolution": 2160}}
    send(client, "radarr", radarr_event())
    assert run_all() == 1
    assert list(silo.uploads) == ["m1"]  # m2 matches too, but it wasn't in the event
    assert arr["calls"] == [("radarr", 1)]  # Radarr asked about that one movie only
    assert store.load_state()["m1"]["overlays"] == ["4K"]
    assert not webhooks._jobs  # found and done: no retries
    assert "Poster updated" in webhooks.EVENTS[0]["status"]


def test_known_title_skips_the_catalog_listing(env):
    silo, arr, client = env
    arr["movie"] = {"501": {"radarr.resolution": 2160}}
    send(client, "radarr", radarr_event())
    run_all()
    assert silo.listed == 1  # first time: not in the id map yet, so Silo's catalog was read once
    arr["movie"] = {"501": {"radarr.resolution": 1080}}  # downgraded: the 4K tag comes off
    send(client, "radarr", radarr_event())
    run_all()
    assert silo.listed == 1 and silo.got == ["m1"]
    assert "m1" not in store.load_state()


def test_upgrade_with_nothing_to_change(env):
    silo, arr, client = env
    send(client, "radarr", radarr_event())
    run_all()
    assert not silo.uploads and webhooks.EVENTS[0]["status"].startswith("Checked")


def test_burst_of_events_becomes_one_refresh(env):
    silo, arr, client = env
    for ep in range(10):
        send(client, "sonarr", {"eventType": "Download", "series": {"id": 7, "title": "Northline", "tvdbId": 701},
                                "episodes": [{"episodeNumber": ep}]})
    assert len(webhooks._jobs) == 1 and len(webhooks.EVENTS) == 1
    run_all()
    assert arr["calls"] == [("sonarr", 7)]


def test_not_on_silo_yet_is_retried_then_left_to_the_schedule(env):
    silo, arr, client = env
    arr["movie"] = {"999": {"radarr.resolution": 2160}}
    send(client, "radarr", radarr_event(tmdb=999, mid=9, title="Brand New"))
    for i in range(len(webhooks.LADDER) - 1):
        run_all()
        assert webhooks._jobs and "Trying again" in webhooks.EVENTS[0]["status"]
    silo.items.append({"content_id": "m9", "_kind": "movie", "title": "Brand New", "tmdb_id": 999, "poster_url": "/p/m9"})
    run_all()
    assert "m9" in silo.uploads and not webhooks._jobs


def test_gives_up_after_the_ladder(env):
    silo, arr, client = env
    send(client, "radarr", radarr_event(tmdb=999, mid=9, title="Never"))
    for _ in webhooks.LADDER:
        run_all()
    assert not webhooks._jobs and "next scheduled run" in webhooks.EVENTS[0]["status"]


def test_waits_for_a_full_run(env):
    silo, arr, client = env
    send(client, "radarr", radarr_event())
    engine._run_lock.acquire()
    try:
        run_all()
    finally:
        engine._run_lock.release()
    job = next(iter(webhooks._jobs.values()))
    assert job["attempt"] == 0 and "Waiting" in job["ev"]["status"]


def test_nothing_uploaded_before_first_apply(env):
    silo, arr, client = env
    cfg = store.load_config()
    cfg["schedule"]["armed"] = False
    store._write("config.json", cfg)
    arr["movie"] = {"501": {"radarr.resolution": 2160}}
    send(client, "radarr", radarr_event())
    run_all()
    assert not silo.uploads and "Apply to Silo" in webhooks.EVENTS[0]["status"]


def test_switched_off(env):
    silo, arr, client = env
    cfg = client.get("/api/config").json()
    cfg["webhooks"]["enabled"] = False
    client.put("/api/config", json=cfg)
    assert send(client, "radarr", radarr_event()).status_code == 409


def test_movie_delete_doesnt_ask_radarr(env):
    silo, arr, client = env
    send(client, "radarr", radarr_event("MovieDelete"))
    run_all()
    assert arr["calls"] == []


def test_import_removes_the_placeholder(env, tmp_path):
    silo, arr, client = env
    root = tmp_path / "ph" / "movies"
    root.mkdir(parents=True)
    cfg = store.load_config()
    cfg["sources"]["placeholders"].update(enabled=True, movies_dir=str(root), tv_dir=str(tmp_path / "ph" / "tv"))
    store.save_config(cfg)
    item = {"kind": "movie", "id": "501", "title": "Saltmarsh", "year": 2024}
    folder = ph.write_placeholder(root, item)
    other = ph.write_placeholder(root, {**item, "id": "502", "title": "Orchard"})
    ph.save_state({"movie:501": {"path": str(folder), "kind": "movie", "title": "Saltmarsh", "ids": {"tmdb_id": "501"}},
                   "movie:502": {"path": str(other), "kind": "movie", "title": "Orchard", "ids": {"tmdb_id": "502"}}})
    send(client, "radarr", radarr_event())
    run_all()
    assert not folder.exists() and other.exists()
    assert list(ph.load_state()) == ["movie:502"]
    assert "Removed its coming-soon placeholder" in webhooks.EVENTS[0]["status"]
    assert webhooks._jobs  # keeps looking a little longer, for the real file showing up on Silo


def test_upgrade_of_title_without_placeholder_keeps_folders(env, tmp_path):
    silo, arr, client = env
    root = tmp_path / "ph" / "movies"
    root.mkdir(parents=True)
    cfg = store.load_config()
    cfg["sources"]["placeholders"].update(enabled=True, movies_dir=str(root))
    store.save_config(cfg)
    other = ph.write_placeholder(root, {"kind": "movie", "id": "502", "title": "Orchard", "year": 2024})
    ph.save_state({"movie:502": {"path": str(other), "kind": "movie", "title": "Orchard", "ids": {"tmdb_id": "502"}}})
    send(client, "radarr", radarr_event("MovieFileDelete"))
    send(client, "radarr", radarr_event("Download", tmdb=777, mid=3, title="Other"))
    run_all()
    assert other.exists()
