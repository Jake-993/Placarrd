"""The public REST API (/api/v1): the key, every area it covers, and labels end to end."""
import base64
import io
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import api as public, engine, labels, main, store, webhooks  # noqa: E402
from app.render import fill_template  # noqa: E402


def jpeg():
    b = io.BytesIO()
    Image.new("RGB", (500, 750), (30, 40, 50)).save(b, "JPEG")
    return b.getvalue()


class FakeSilo:
    def __init__(self, items):
        self.items, self.uploads = items, {}

    def list_items(self, kind, library_id=None, **kw):
        return [i for i in self.items if i["_kind"] == kind]

    def get_item(self, cid):
        return next((i for i in self.items if i["content_id"] == cid), None)

    def download(self, url):
        return jpeg()

    def download_poster(self, cid, url):
        return jpeg()

    def upload_poster(self, cid, data):
        self.uploads[cid] = data

    def ping(self):
        return True


REQ = {"id": "req", "name": "Requested", "enabled": True, "slot": "Top", "applies": "both", "match": "all",
       "conditions": [{"field": "api.labels", "op": "contains", "value": "requested"}],
       "layers": [{"id": "l1", "type": "text", "text": "{api.text}", "x": 0, "y": 0, "w": 1000, "h": 120}]}
BASE = {"id": "base", "name": "Base", "enabled": True, "slot": "Main", "applies": "movie", "match": "all",
        "conditions": [{"field": "silo.title", "op": "eq", "value": "Orchard"}],
        "layers": [{"id": "l2", "type": "rect", "x": 0, "y": 0, "w": 100, "h": 100, "fill": "#ff0000"}]}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DATA", tmp_path / "data")
    monkeypatch.delenv("PLACARRD_API_KEY", raising=False)
    monkeypatch.delenv("PLACARRD_PASSWORD", raising=False)
    webhooks._jobs.clear()
    webhooks.EVENTS.clear()
    engine.LAST.update(indexes=None, full=False)
    labels._cache.update(mtime=None, data={})
    silo = FakeSilo([
        {"content_id": "m1", "_kind": "movie", "title": "Saltmarsh", "year": 2024, "tmdb_id": 501, "poster_url": "/p/m1"},
        {"content_id": "m2", "_kind": "movie", "title": "Orchard", "tmdb_id": 502, "poster_url": "/p/m2"},
        {"content_id": "s1", "_kind": "series", "title": "Northline", "tvdb_id": 701, "poster_url": "/p/s1"},
    ])
    monkeypatch.setattr(engine, "silo_client", lambda cfg: silo)
    cfg = store.load_config()
    cfg["overlays"] = [REQ, BASE]
    cfg["schedule"]["armed"] = True
    cfg["silo"]["url"] = "http://silo"
    store.save_config(cfg)
    monkeypatch.setattr(main, "_cache", {})
    c = TestClient(main.app)
    c.headers["X-Api-Key"] = public.ensure_key()
    return silo, c


# ------------------------------------------------------------------ the key
def test_key_is_needed_except_for_health_and_docs(env):
    _, c = env
    key = c.headers.pop("X-Api-Key")
    assert c.get("/api/v1/health").json()["status"] == "ok"
    assert c.get("/api/v1/openapi.json").status_code == 200
    assert c.get("/api/docs").status_code == 200
    assert c.get("/api/v1/status").status_code == 401
    assert c.get("/api/v1/status", headers={"X-Api-Key": "wrong"}).status_code == 401
    assert c.get("/api/v1/overlays", headers={"X-Api-Key": key}).status_code == 200
    assert c.get("/api/v1/collections").status_code == 401
    assert c.get("/api/v1/collections", headers={"X-Api-Key": key}).status_code == 200
    assert c.get("/api/v1/overlays", headers={"Authorization": f"Bearer {key}"}).status_code == 200
    assert c.get(f"/api/v1/overlays?apikey={key}").status_code == 200
    assert len(key) == 32


def test_rotate_and_ui_saves_keep_the_key(env):
    _, c = env
    old = c.headers["X-Api-Key"]
    cfg = c.get("/api/config").json()
    assert cfg["api"]["key"] == store.SECRET_MASK
    assert c.put("/api/config", json=cfg).status_code == 200
    assert public.ensure_key() == old
    new = c.post("/api/v1/key/rotate").json()["key"]
    assert new != old and c.get("/api/v1/status").status_code == 401
    assert c.get("/api/v1/status", headers={"X-Api-Key": new}).status_code == 200
    assert c.get("/api/apikey").json()["key"] == new


def test_env_key(env, monkeypatch):
    _, c = env
    monkeypatch.setenv("PLACARRD_API_KEY", "from-env-key")
    assert c.get("/api/v1/status").status_code == 401
    c.headers["X-Api-Key"] = "from-env-key"
    assert c.get("/api/v1/status").status_code == 200
    assert c.post("/api/v1/key/rotate").status_code == 409


def test_login_does_not_block_the_api(env, monkeypatch):
    _, c = env
    monkeypatch.setenv("PLACARRD_PASSWORD", "pw")
    assert c.get("/api/config").status_code == 401
    assert c.get("/api/v1/status").status_code == 200
    c.headers.pop("X-Api-Key")
    assert c.get("/api/v1/status").status_code == 401


def test_openapi_documents_every_area(env):
    _, c = env
    spec = c.get("/api/v1/openapi.json").json()
    tags = {t for p in spec["paths"].values() for op in p.values() for t in op.get("tags", [])}
    assert {"System", "Overlays", "Library", "Labels", "Runs", "Settings", "Placeholders", "Webhooks", "Images", "Backup", "Collections"} <= tags
    schemes = spec["components"]["securitySchemes"]
    assert {"APIKeyHeader", "APIKeyQuery", "HTTPBearer"} <= set(schemes)
    assert "security" not in spec["paths"]["/health"]["get"]
    assert spec["paths"]["/status"]["get"]["security"]


# ------------------------------------------------------------------ overlays
def test_overlay_crud(env):
    _, c = env
    assert [o["id"] for o in c.get("/api/v1/overlays").json()] == ["req", "base"]
    r = c.post("/api/v1/overlays?position=top", json={"name": "New", "layers": [{"type": "rect"}]})
    assert r.status_code == 201
    new = r.json()
    assert new["layers"][0]["id"] and c.get("/api/v1/overlays").json()[0]["id"] == new["id"]
    assert c.post("/api/v1/overlays", json={"id": "req", "name": "Dup"}).status_code == 409
    assert c.patch(f"/api/v1/overlays/{new['id']}", json={"enabled": False}).json()["enabled"] is False
    assert [o["id"] for o in c.get("/api/v1/overlays?enabled=false").json()] == [new["id"]]
    assert c.put(f"/api/v1/overlays/{new['id']}", json={"name": "Swapped", "layers": []}).json()["name"] == "Swapped"
    assert [o["id"] for o in c.put("/api/v1/overlays/order", json={"ids": ["base"]}).json()] == ["base", new["id"], "req"]
    assert c.put("/api/v1/overlays/order", json={"ids": ["nope"]}).status_code == 404
    assert c.delete(f"/api/v1/overlays/{new['id']}").status_code == 204
    assert c.get(f"/api/v1/overlays/{new['id']}").status_code == 404
    c.delete("/api/v1/overlays/base")
    assert c.delete("/api/v1/overlays/req").status_code == 409


def test_overlay_export_import_and_preview(env):
    _, c = env
    exp = c.get("/api/v1/overlays/export?ids=base").json()
    got = c.post("/api/v1/overlays/import", json=exp).json()
    assert len(got) == 1 and got[0]["id"] != "base"
    assert len(c.get("/api/v1/overlays").json()) == 3
    assert c.post("/api/v1/overlays/import?mode=replace", json=exp).status_code == 201
    assert len(c.get("/api/v1/overlays").json()) == 1
    assert c.post("/api/v1/overlays/import", json={"nope": 1}).status_code == 400
    oid = c.get("/api/v1/overlays").json()[0]["id"]
    r = c.get(f"/api/v1/overlays/{oid}/preview?content_id=m2")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert len(c.get("/api/v1/overlays/presets").json()) > 3


def test_share_codes_and_links(env, monkeypatch):
    _, c = env
    code = c.get("/api/v1/overlays/export?ids=req,base&format=code&name=Pack").json()
    assert code["overlays"] == 2 and code["code"].startswith("placarrd1:")
    assert c.get("/api/v1/overlays/export?ids=nope").status_code == 404
    prev = c.post("/api/v1/overlays/import/preview", json={"code": code["code"]}).json()
    assert prev["name"] == "Pack" and [o["index"] for o in prev["overlays"]] == [0, 1]
    assert len(c.get("/api/v1/overlays").json()) == 2  # a preview adds nothing
    got = c.post("/api/v1/overlays/import?position=top", json={"code": code["code"], "pick": [1]}).json()
    assert [o["name"] for o in got] == ["Base"] and c.get("/api/v1/overlays").json()[0]["id"] == got[0]["id"]

    import requests

    class Resp:
        def __init__(self, body):
            self.raw = io.BytesIO(body.encode())
            self.raw.read = lambda n, decode_content=True, _r=self.raw: _r.getvalue()[:n]
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def raise_for_status(self): pass

    asked = []
    pages = {"https://gist.githubusercontent.com/someone/abc123/raw": code["code"] + "\n",
             "https://example.com/pack.placarrd.json": c.get("/api/v1/overlays/export?ids=req").text}

    def fake_get(url, **kw):
        asked.append(url)
        if url not in pages:
            raise requests.ConnectionError("nope")
        return Resp(pages[url])

    monkeypatch.setattr(requests, "get", fake_get)
    r = c.post("/api/v1/overlays/import/preview", json={"url": "https://gist.github.com/someone/abc123"})
    assert r.status_code == 200 and len(r.json()["overlays"]) == 2 and asked[-1].endswith("/abc123/raw")
    r = c.post("/api/v1/overlays/import", json={"code": "https://example.com/pack.placarrd.json"})  # a link pasted in the code box
    assert r.status_code == 201 and [o["name"] for o in r.json()] == ["Requested"]
    r = c.post("/api/v1/overlays/import", json={"url": "https://example.com/missing"})
    assert r.status_code == 400 and "Couldn't download" in r.json()["detail"]
    assert c.post("/api/v1/overlays/import", json={"url": "file:///etc/passwd"}).status_code == 400
    assert "/overlays/import/preview" in c.get("/api/v1/openapi.json").json()["paths"]


# ------------------------------------------------------------------ library and labels
def test_library(env):
    _, c = env
    page = c.get("/api/v1/library").json()
    assert page["total"] == 3 and page["items"][0]["fields"] is None
    assert [t["content_id"] for t in c.get("/api/v1/library?kind=movie&has_overlay=true").json()["items"]] == ["m2"]
    assert [t["content_id"] for t in c.get("/api/v1/library?tmdb_id=501").json()["items"]] == ["m1"]
    assert c.get("/api/v1/library?q=north&limit=1").json()["items"][0]["title"] == "Northline"
    one = c.get("/api/v1/library/m2").json()
    assert one["overlays"] == ["base"] and one["fields"]["silo.title"] == "Orchard" and one["ids"] == {"tmdb_id": "502"}
    assert c.get("/api/v1/library/nope").status_code == 404
    assert c.get("/api/v1/library/m2/preview").headers["content-type"] == "image/jpeg"
    assert c.get("/api/v1/library/m2/poster?w=100").status_code == 200


def test_label_by_tmdb_id_draws_its_overlay(env):
    silo, c = env
    r = c.put("/api/v1/titles/movie/tmdb/501/labels/requested", json={"text": "Requested by Sam", "expires_in_days": 7})
    assert r.status_code == 200, r.text
    assert r.json()["label"]["text"] == "Requested by Sam" and r.json()["refresh"] == "Queued"
    t = c.get("/api/v1/library/m1").json()
    assert t["labels"][0]["name"] == "requested" and t["overlays"] == ["req"]
    assert t["fields"]["api.text"] == "Requested by Sam" and t["fields"]["api.expires_in"] == 6
    assert fill_template("{api.text.requested}", t["fields"]) == "Requested by Sam"
    webhooks.process_due(time.time() + 1)
    assert "m1" in silo.uploads
    assert [e["app"] for e in c.get("/api/v1/webhooks").json()["events"]] == ["api"]
    assert c.get("/api/v1/library?label=requested").json()["total"] == 1
    assert c.get("/api/v1/labels").json()[0]["target"] == "movie:tmdb_id:501"
    assert c.delete("/api/v1/titles/movie/tmdb/501/labels/requested").json()["removed"] == 1
    assert c.get("/api/v1/library/m1").json()["overlays"] == []


def test_label_by_silo_id_and_expiry(env, monkeypatch):
    _, c = env
    assert c.put("/api/v1/library/s1/labels/leaving", json={"text": "Leaving Friday"}).json()["refresh"] == "Queued"
    assert c.put("/api/v1/library/s1/labels/Bad-Name", json={}).status_code == 422
    c.put("/api/v1/library/s1/labels/soon", json={"expires_in_days": 1}, params={"refresh": "false"})
    assert {l["name"] for l in c.get("/api/v1/library/s1").json()["labels"]} == {"leaving", "soon"}
    monkeypatch.setattr(labels, "_now", lambda: time.time() + 2 * 86400)
    assert [l["name"] for l in c.get("/api/v1/labels").json()] == ["leaving"]
    assert c.delete("/api/v1/library/s1/labels").json()["removed"] == 1


def test_refresh_needs_an_applied_install(env):
    _, c = env
    cfg = store.load_config()
    cfg["schedule"]["armed"] = False
    store._write("config.json", cfg)
    assert c.post("/api/v1/library/m1/refresh").status_code == 409
    r = c.put("/api/v1/titles/movie/tmdb/501/labels/x", json={}).json()
    assert r["label"] and r["refresh"].startswith("Not refreshed")
    assert c.post("/api/v1/titles/refresh", json={"kind": "movie"}).status_code == 422


# ------------------------------------------------------------------ runs, settings, the rest
def test_runs(env):
    silo, c = env
    r = c.post("/api/v1/runs", json={"dry": False})
    assert r.status_code == 202
    cur = c.get("/api/v1/runs/current?log=true&results=true").json()
    assert cur["running"] is False and cur["summary"]["applied"] == 1 and cur["log"] and cur["results"]
    assert set(silo.uploads) == {"m2"}
    st = c.get("/api/v1/status").json()
    assert st["posters_with_overlays"] == 1 and st["run"]["finished_at"]


def test_partial_runs(env):
    silo, c = env
    r = c.post("/api/v1/runs", json={"kind": "series"})
    assert r.status_code == 202 and not silo.uploads
    cur = c.get("/api/v1/runs/current").json()
    assert cur["scope"] == "Shows overlays" and cur["progress"]["percent"] in (None, 100)
    assert c.post("/api/v1/runs", json={"kind": "movie"}).status_code == 202
    assert set(silo.uploads) == {"m2"}
    assert c.post("/api/v1/runs", json={"overlay": "nope"}).status_code == 404
    assert c.post("/api/v1/runs", json={"kind": "films"}).status_code == 422
    oid = store.load_config()["overlays"][0]["id"]
    assert c.post("/api/v1/runs", json={"overlay": oid, "dry": True}).status_code == 202
    assert c.get("/api/v1/runs/current").json()["scope"].endswith("overlay")


def test_cancel_when_idle(env):
    _, c = env
    assert c.post("/api/v1/runs/cancel").status_code == 409


def test_settings(env):
    _, c = env
    s = c.get("/api/v1/settings").json()
    assert "overlays" not in s and "api" not in s and "token" not in s["webhooks"]
    r = c.patch("/api/v1/settings", json={"schedule": {"time": "03:15", "armed": False},
                                          "sources": {"tmdb": {"enabled": True, "api_key": "abc"}}})
    assert r.status_code == 200
    assert r.json()["schedule"]["time"] == "03:15" and r.json()["sources"]["tmdb"]["api_key"] == store.SECRET_MASK
    cfg = store.load_config()
    assert cfg["schedule"]["armed"] is True and cfg["sources"]["tmdb"]["api_key"] == "abc"
    c.patch("/api/v1/settings", json={"sources": {"tmdb": {"api_key": store.SECRET_MASK}}})
    assert store.load_config()["sources"]["tmdb"]["api_key"] == "abc"
    assert c.patch("/api/v1/settings", json={"overlays": []}).status_code == 400
    assert c.patch("/api/v1/settings", json={"sources": {"nope": {}}}).status_code == 400
    assert {s["key"] for s in c.get("/api/v1/services").json()} >= {"sonarr", "radarr", "tmdb"}


def test_system_and_misc(env):
    _, c = env
    assert c.get("/api/v1/connections").json()["silo"]["ok"] is True
    assert c.post("/api/v1/connections/nope/test").status_code == 404
    assert any(f["key"] == "api.labels" for f in c.get("/api/v1/meta").json()["fields"])
    assert c.get("/api/v1/placeholders").json() == []
    old = c.get("/api/v1/webhooks").json()["sonarr_path"]
    assert c.post("/api/v1/webhooks/token").json()["sonarr_path"] != old


def test_placeholder_trailer_quality(env):
    _, c = env
    from app import placeholders
    t = c.get("/api/v1/placeholders/trailers").json()
    assert t["enabled"] is False and t["quality"] == "720p" and t["choices"] == ["360p", "480p", "720p", "1080p", "best"]
    assert t["titles"] == [] and t["per_run"] == 3
    t = c.patch("/api/v1/placeholders/trailers", json={"enabled": True, "quality": "1080p"}).json()
    assert t["enabled"] is True and t["quality"] == "1080p"
    assert store.load_config()["sources"]["placeholders"]["trailer_quality"] == "1080p"
    assert c.patch("/api/v1/placeholders/trailers", json={"quality": "8k"}).status_code == 422
    # the generic settings route takes it too, and checks it the same way
    assert c.patch("/api/v1/settings", json={"sources": {"placeholders": {"trailer_quality": "480p"}}}).status_code == 200
    assert c.patch("/api/v1/settings", json={"sources": {"placeholders": {"trailer_quality": "huge"}}}).status_code == 400
    assert c.get("/api/v1/placeholders/trailers").json()["quality"] == "480p"
    placeholders.save_state({"movie:1": {"title": "Soon", "release": "2027-01-01", "trailer_state": {
        "state": "done", "quality": "1080p", "height": 1080, "want": "480p", "why": "blocked", "tried": 1766000000}},
        "movie:2": {"title": "Later", "release": "2027-02-01"}})
    rows = c.get("/api/v1/placeholders/trailers").json()["titles"]
    assert [(r["key"], r["state"], r["quality"], r["want"]) for r in rows] == [("movie:1", "done", "1080p", "480p"), ("movie:2", "waiting", None, None)]
    spec = c.get("/api/v1/openapi.json").json()
    assert "patch" in spec["paths"]["/placeholders/trailers"] and "get" in spec["paths"]["/placeholders/trailers"]
    svc = next(s for s in c.get("/api/v1/services").json() if s["key"] == "placeholders")
    q = next(i for i in svc["setting_info"] if i["key"] == "trailer_quality")
    assert q["type"] == "choice" and q["default"] == "720p" and q["choices"][0][0] == "360p"


def test_images(env):
    _, c = env
    b = io.BytesIO()
    Image.new("RGBA", (20, 10)).save(b, "PNG")
    r = c.post("/api/v1/images", files={"file": ("logo.png", b.getvalue(), "image/png")})
    assert r.status_code == 201 and r.json()["name"] == "logo.png"
    got = c.get("/api/v1/images").json()
    assert got[0] == "logo.png" and "christmas-tinsel.png" in got  # yours, then the built-in ones
    assert c.delete("/api/v1/images/christmas-tinsel.png").status_code == 409
    assert c.get("/api/v1/images/logo.png").headers["content-type"] == "image/png"
    assert c.delete("/api/v1/images/logo.png").status_code == 204
    assert c.get("/api/v1/images/logo.png").status_code == 404


def test_backup_round_trip(env):
    _, c = env
    c.put("/api/v1/titles/movie/tmdb/501/labels/requested", json={"text": "Hi"}, params={"refresh": "false"})
    b = io.BytesIO()
    Image.new("RGBA", (20, 10)).save(b, "PNG")
    c.post("/api/v1/images", files={"file": ("logo.png", b.getvalue(), "image/png")})
    key = c.headers["X-Api-Key"]
    bk = c.get("/api/v1/backup").json()
    assert bk["placarrd_backup"] == 1 and "api" not in bk["config"] and "logo.png" in bk["images"]
    assert key not in str(bk)
    c.delete("/api/v1/overlays/base")
    c.delete("/api/v1/titles/movie/tmdb/501/labels/requested")
    r = c.post("/api/v1/backup", json=bk)
    assert r.status_code == 200 and r.json() == {"ok": True, "overlays": 2, "images": 1, "labels": 1}
    assert public.ensure_key() == key
    assert c.post("/api/v1/backup", json={"config": {}}).status_code == 400
    assert base64.b64decode(bk["images"]["logo.png"])[:4] == b"\x89PNG"


def test_copy_layers_and_rules(env):
    _, c = env
    got = c.post("/api/v1/overlays/base/copy", json={"layers": ["l2"]}).json()
    ids = [o["id"] for o in c.get("/api/v1/overlays").json()]
    assert ids == ["req", "base", got["id"]] and got["name"] == "Base copy" and got["slot"] == "Main"
    assert got["layers"][0]["fill"] == "#ff0000" and got["layers"][0]["id"] != "l2" and got["conditions"] == []
    to = c.post("/api/v1/overlays/req/copy", json={"to": "base", "rules": [0], "layers": "all"}).json()
    assert to["id"] == "base" and len(to["conditions"]) == 2 and len(to["layers"]) == 2
    assert to["conditions"][1]["field"] == "api.labels"
    assert c.post("/api/v1/overlays/req/copy", json={}).status_code == 400
    assert c.post("/api/v1/overlays/req/copy", json={"rules": [5]}).status_code == 404
    assert c.post("/api/v1/overlays/req/copy", json={"layers": ["nope"]}).status_code == 404
    assert c.post("/api/v1/overlays/req/copy", json={"to": "nope", "rules": "all"}).status_code == 404

def test_overlay_preview_with_others(env, monkeypatch):
    _, c = env
    drawn = []
    monkeypatch.setattr(public, "render_to_jpeg", lambda img, layers, fields, quality=88: drawn.append(layers) or b"jpg")
    ovs = {o["id"]: o for o in c.get("/api/v1/overlays").json()}
    n_req, n_base = len(ovs["req"]["layers"]), len(ovs["base"]["layers"])
    assert c.get("/api/v1/overlays/req/preview").status_code == 200
    assert len(drawn[-1]) == n_req
    assert c.get("/api/v1/overlays/req/preview?with=base").status_code == 200
    assert drawn[-1] == ovs["base"]["layers"] + ovs["req"]["layers"]  # higher in the list draws on top
    assert c.get("/api/v1/overlays/req/preview?with=nope").status_code == 404
    # same slot: left out, since only one of them shows on a poster
    c.post("/api/v1/overlays", json={"id": "alt", "name": "Alt", "slot": "Top", "layers": [{"type": "rect"}]})
    c.get("/api/v1/overlays/req/preview?with=alt,base")
    assert len(drawn[-1]) == n_req + n_base
    c.patch("/api/v1/overlays/alt", json={"show_with": ["req", "gone"]})
    assert c.get("/api/v1/overlays/alt").json()["show_with"] == ["req"]  # unknown ids are dropped
    c.get("/api/v1/overlays/req/preview?with=alt")
    assert len(drawn[-1]) == n_req + 1  # paired, so the same slot is fine
    c.patch("/api/v1/overlays/alt", json={"enabled": False})
    c.get("/api/v1/overlays/req/preview?with=alt")
    assert len(drawn[-1]) == n_req  # switched off: never drawn
    c.get("/api/v1/overlays/base/preview?content_id=sample:movie&with=auto")
    assert len(drawn[-1]) == n_base


def test_active_dates(env):
    from datetime import date, timedelta
    _, c = env
    today, tomorrow = date.today(), date.today() + timedelta(days=1)
    md = lambda d: d.strftime("%m-%d")
    now = {"name": "Now", "slot": "Corner", "active": {"from": md(today), "to": md(today)},
           "layers": [{"type": "rect", "x": 0, "y": 0, "w": 10, "h": 10}]}
    r = c.post("/api/v1/overlays", json=now)
    nid = r.json()["id"]
    assert r.status_code == 201 and r.json()["active"] == now["active"] and r.json()["active_now"] is True
    later = c.post("/api/v1/overlays", json={**now, "name": "Later", "slot": "Tag", "active": {"from": md(tomorrow), "to": md(tomorrow)}}).json()
    assert later["active_now"] is False
    assert c.get("/api/v1/overlays/req").json()["active_now"] is True and c.get("/api/v1/overlays/req").json().get("active") is None
    assert [o["name"] for o in c.get("/api/v1/overlays?active_now=false").json()] == ["Later"]
    # dates and no rules: every title gets it while they last
    lib = {t["content_id"]: t["overlays"] for t in c.get("/api/v1/library").json()["items"]}
    assert all(nid in lib[k] for k in ("m1", "m2", "s1"))
    assert not any(later["id"] in got for got in lib.values())
    bad = c.patch(f"/api/v1/overlays/{later['id']}", json={"active": {"from": "02-30", "to": "03-01"}})
    assert bad.status_code == 400 and "month-day" in bad.json()["detail"]
    easter = c.patch(f"/api/v1/overlays/{later['id']}", json={"active": {"from": "Easter - 2", "to": "easter+1"}}).json()
    assert easter["active"] == {"from": "easter-2", "to": "easter+1"}
    assert c.patch(f"/api/v1/overlays/{later['id']}", json={"active": None}).json().get("active") is None


def test_seasonal_pack(env):
    _, c = env
    pack = c.get("/api/v1/overlays/presets?seasonal=true").json()
    assert pack and all(p["active"] and p["enabled"] is False for p in pack)
    assert not any(p.get("active") for p in c.get("/api/v1/overlays/presets?seasonal=false").json())
    assert "christmas-tinsel.png" in c.get("/api/v1/images").json()
    assert c.get("/api/v1/images/christmas-tinsel.png").status_code == 200
    r = c.post("/api/v1/overlays/presets/seasonal?names=Christmas,halloween")
    assert r.status_code == 201 and [o["name"] for o in r.json()] == ["Christmas", "Halloween"] and r.json()[0]["enabled"]
    assert c.post("/api/v1/overlays/presets/seasonal?names=Christmas").json() == []  # already there
    added = c.post("/api/v1/overlays/presets/seasonal?enabled=false").json()
    assert "Christmas" not in [o["name"] for o in added] and len(added) == len(pack) - 2
    assert c.post("/api/v1/overlays/presets/seasonal?names=Arbor day").status_code == 400
    names = [o["name"] for o in c.get("/api/v1/overlays").json()]
    assert names[:2] == ["Requested", "Base"] and names.count("Christmas") == 1


def test_sharing_a_seasonal_frame_leaves_out_built_in_images(env):
    _, c = env
    xmas = c.post("/api/v1/overlays/presets/seasonal?names=Christmas").json()[0]
    got = c.get(f"/api/v1/overlays/export?ids={xmas['id']}&format=code").json()
    assert got["overlays"] == 1 and got["images"] == 0  # every install has them, so the code stays short
    pre = c.post("/api/v1/overlays/import/preview", json={"code": got["code"]}).json()
    assert pre["overlays"][0]["layers"][0]["asset"] == "christmas-tinsel.png"
    added = c.post("/api/v1/overlays/import", json={"code": got["code"]}).json()
    assert added[0]["layers"][0]["asset"] == "christmas-tinsel.png" and added[0]["active"] == xmas["active"]


def test_overlay_readability(env):
    _, c = env
    big = {"id": "t1", "type": "text", "text": "LEAVING SOON", "x": 50, "y": 50, "w": 900, "h": 120, "font_size": 100, "font": "narrow"}
    tiny = {"id": "t2", "type": "text", "text": "4K", "x": 50, "y": 300, "w": 300, "h": 60, "font_size": 40}
    squeezed = {"id": "t3", "type": "text", "text": "A VERY LONG LABEL THAT HAS TO SHRINK", "x": 50, "y": 500, "w": 300, "h": 120, "font_size": 100}
    blank = {"id": "t4", "type": "text", "text": "  ", "x": 50, "y": 700, "w": 300, "h": 120, "font_size": 100}
    c.post("/api/v1/overlays", json={"id": "rd", "name": "Readable", "layers": [big, tiny, squeezed, blank]})
    r = c.get("/api/v1/overlays/rd/readability")
    assert r.status_code == 200
    got = r.json()
    by = {t["layer"]: t for t in got["texts"]}
    assert set(by) == {"t1", "t2", "t3"}  # blank text draws nothing
    assert by["t1"]["readable"] and by["t1"]["font_size"] == 100 and by["t1"]["tv_px"] == 24
    assert not by["t2"]["readable"]
    assert not by["t3"]["readable"] and by["t3"]["font_size"] < 40  # shrink-to-fit counts
    assert got["readable"] is False and got["min_font_size"] == 50
    border = {"id": "b", "type": "border", "thickness": 30, "top": {"text": "NEW EPISODE", "font_size": 100}}
    c.post("/api/v1/overlays", json={"id": "rb", "name": "Framed", "layers": [border]})
    got = c.get("/api/v1/overlays/rb/readability").json()
    assert got["readable"] and got["texts"][0]["text"] == "NEW EPISODE" and got["texts"][0]["layer"] == "b-0"
    assert c.get("/api/v1/overlays/nope/readability").status_code == 404


def test_collection_release_years_over_the_api(env):
    _, c = env
    got = c.post("/api/v1/collections", json={"name": "Recent", "kind": "rules",
                                               "conditions": [{"field": "silo.title", "op": "exists"}],
                                               "years": {"from": 2025}})
    assert got.status_code == 201 and got.json()["years"] == {"from": 2025, "to": None}
    cid = got.json()["id"]
    assert c.patch(f"/api/v1/collections/{cid}", json={"years": {"from": 2010, "to": 1999}}).json()["years"] == {"from": 1999, "to": 2010}
    assert c.patch(f"/api/v1/collections/{cid}", json={"years": {"from": None, "to": None}}).json()["years"] == {"from": None, "to": None}
    spec = c.get("/api/v1/openapi.json").json()
    op = spec["paths"]["/collections/{cid}"]["patch"]
    assert "years" in op["description"] and op["requestBody"]["content"]["application/json"]["example"]["years"]["from"] == 2025
