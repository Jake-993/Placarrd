"""Posters for list titles that aren't on Silo yet (app/art.py)."""
import io
import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import art, missing, store  # noqa: E402


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DATA", tmp_path)
    art._misses.clear()


def jpeg(w=600, h=900):
    b = io.BytesIO(); Image.new("RGB", (w, h), (120, 30, 30)).save(b, "JPEG"); return b.getvalue()


class Resp:
    def __init__(self, body=None, js=None, ok=True):
        self.content, self._js, self.ok = body, js, ok
    def json(self): return self._js
    def raise_for_status(self): pass


class Session:
    calls = []
    def __init__(self, routes): self.routes = routes
    def get(self, url, params=None, timeout=None):
        Session.calls.append(url)
        for k, v in self.routes.items():
            if k in url:
                return v
        return Resp(ok=False)


def test_tmdb_poster_is_fetched_resized_and_kept(monkeypatch):
    routes = {"/3/movie/123": Resp(js={"poster_path": "/p.jpg"}), "image.tmdb.org": Resp(body=jpeg())}
    monkeypatch.setattr(art, "_session", lambda h: Session(routes))
    cfg = {"sources": {"tmdb": {"api_key": "k"}}}
    got = art.poster(cfg, "movie", {"tmdb_id": "123"})
    assert Image.open(io.BytesIO(got)).width == art.WIDTH
    Session.calls.clear()
    assert art.poster(cfg, "movie", {"tmdb_id": "123"}) == got and not Session.calls  # from /data/art


def test_falls_back_to_radarr_and_remembers_misses(monkeypatch):
    class Arr:
        def __init__(self, conf, kind): pass
        def lookup(self, e):
            return {"images": [{"coverType": "poster", "remoteUrl": "http://img/x.jpg"}]} if e.get("tmdb_id") == "7" else None
    monkeypatch.setattr(missing, "Arr", Arr)
    monkeypatch.setattr(art, "_session", lambda h: Session({"http://img/x.jpg": Resp(body=jpeg(200, 300))}))
    cfg = {"sources": {"radarr": {"enabled": True, "url": "http://r", "api_key": "k"}}}
    assert art.poster(cfg, "movie", {"tmdb_id": "7"})
    assert art.poster(cfg, "movie", {"tmdb_id": "8"}) is None and "movie-tmdb-8" in art._misses


def test_odd_ids_are_refused():
    assert art.poster({}, "movie", {"tmdb_id": "../etc"}) is None and art.poster({}, "movie", {}) is None
