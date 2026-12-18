"""The library page: Silo is read once, not on every save, and old data is shown while a fresh copy loads."""
import gzip
import sys
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import engine, main, sources, store  # noqa: E402


class FakeSilo:
    def __init__(self, items):
        self.items, self.listed = items, 0
        self.gate = None  # set to an Event to hold list_items until it's released

    def list_items(self, kind, library_id=None, **kw):
        if self.gate:
            self.gate.wait(5)
        self.listed += 1
        return [i for i in self.items if i["_kind"] == kind]


TAG = {"id": "t1", "name": "Trending", "enabled": True, "slot": "Main", "applies": "both", "match": "all",
       "conditions": [{"field": "silo.title", "op": "contains", "value": "Show"}],
       "layers": [{"id": "l1", "type": "rect", "x": 0, "y": 0, "w": 100, "h": 100, "fill": "#ff0000"}]}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DATA", tmp_path)
    monkeypatch.setattr(main, "_cache", {})
    items = [{"content_id": f"s{i}", "title": f"Show {i}", "tmdb_id": i, "_kind": "series"} for i in range(300)]
    items += [{"content_id": f"m{i}", "title": f"Movie {i}", "tmdb_id": 1000 + i, "_kind": "movie"} for i in range(300)]
    silo = FakeSilo(items)
    monkeypatch.setattr(engine, "silo_client", lambda cfg: silo)
    monkeypatch.setattr(engine, "gather", lambda settings, tz: ({}, {}))
    cfg = store.load_config()
    cfg["silo"]["url"] = "http://silo"
    cfg["overlays"] = [TAG]
    store.save_config(cfg)
    return silo, TestClient(main.app)


def rows(client, **kw):
    return {r["content_id"]: r for r in client.get("/api/library", params=kw).json()["rows"]}


def test_saving_overlays_does_not_reread_silo(env):
    silo, client = env
    assert rows(client)["s1"]["overlays"] == ["t1"]
    assert silo.listed == 2  # shows and movies, once
    cfg = client.get("/api/config").json()
    cfg["overlays"][0]["conditions"][0]["value"] = "Movie"
    assert client.put("/api/config", json=cfg).status_code == 200
    got = rows(client)
    assert got["s1"]["overlays"] == [] and got["m1"]["overlays"] == ["t1"]  # re-picked with the new rule
    assert silo.listed == 2  # without asking Silo again


def test_changing_silo_settings_rereads_it(env):
    silo, client = env
    rows(client)
    cfg = client.get("/api/config").json()
    cfg["silo"]["library_id"] = "lib2"
    client.put("/api/config", json=cfg)
    rows(client)
    assert silo.listed == 4


def test_old_data_is_shown_while_fresh_data_loads(env):
    silo, client = env
    rows(client)
    inp = main._cache["inputs"]
    main._cache["inputs"] = (time.time() - main.PLAN_TTL - 1, *inp[1:])
    silo.gate = threading.Event()
    silo.items.append({"content_id": "s-new", "title": "Show new", "tmdb_id": 9999, "_kind": "series"})
    t0 = time.time()
    first = rows(client)
    assert time.time() - t0 < 2 and "s-new" not in first  # answered at once from what we had
    silo.gate.set()
    for _ in range(50):
        if main._cache["inputs"][0] > t0:
            break
        time.sleep(0.05)
    assert "s-new" in rows(client)


def test_refresh_waits_for_fresh_data(env):
    silo, client = env
    rows(client)
    silo.items.append({"content_id": "s-new", "title": "Show new", "tmdb_id": 9999, "_kind": "series"})
    assert "s-new" not in rows(client)
    assert "s-new" in rows(client, refresh="true")


def test_run_keeps_showing_the_library(env, monkeypatch):
    silo, client = env
    rows(client)
    monkeypatch.setattr(engine, "run", lambda *a, **k: None)
    assert client.post("/api/run", json={"dry": True}).status_code == 200
    assert len(rows(client)) == 600  # stale but shown, refreshed behind


def test_library_is_compressed(env):
    _, client = env
    r = client.get("/api/library", headers={"Accept-Encoding": "gzip"})
    assert r.headers["content-encoding"] == "gzip" and len(r.json()["rows"]) == 600
    raw = client.get("/api/library", headers={"Accept-Encoding": "identity"})
    assert "content-encoding" not in raw.headers
    assert len(gzip.compress(raw.content)) < len(raw.content) / 4


def test_sources_are_fetched_side_by_side(monkeypatch):
    def slow(c, clock):
        time.sleep(0.4)
        return sources.Index()
    for k in ("radarr", "sonarr", "tmdb"):
        monkeypatch.setitem(sources.FETCHERS, k, slow)
    t0 = time.time()
    out, errors = sources.gather({k: {"enabled": True} for k in ("radarr", "sonarr", "tmdb")}, "UTC")
    assert set(out) == {"radarr", "sonarr", "tmdb"} and not errors
    assert time.time() - t0 < 1.0
