"""HTTP API: bad input, path tricks, partial configs."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient  # noqa: E402

from app import main, store  # noqa: E402


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DATA", tmp_path)
    main._cache.clear()
    return TestClient(main.app)


def test_meta_and_pages(client):
    assert client.get("/").status_code == 200
    m = client.get("/api/meta").json()
    assert m["fields"] and m["ops"] and m["sources"]
    assert client.get("/app.js").status_code == 200
    assert client.get("/fonts/Inter-Black.otf").status_code == 200


@pytest.mark.parametrize("body", [{}, {"overlays": "nope"}, {"overlays": []}, [], "x", {"overlays": [{"name": "x"}]}])
def test_bad_config_is_rejected(client, body):
    before = client.get("/api/config").json()
    r = client.put("/api/config", json=body)
    assert r.status_code in (400, 422)
    assert client.get("/api/config").json()["overlays"] == before["overlays"]


def test_config_round_trip(client):
    cfg = client.get("/api/config").json()
    cfg["overlays"][0]["name"] = "Renamed"
    r = client.put("/api/config", json=cfg)
    assert r.status_code == 200 and r.json()["overlays"][0]["name"] == "Renamed"


@pytest.mark.parametrize("src", ["sample:../../main", "..%2F..%2Fapp%2Fmain", "sample:", "a b", "x" * 300, "sample:nope"])
def test_poster_paths(client, src):
    r = client.get(f"/api/poster/{src}")
    assert r.status_code in (400, 404, 502)


def test_render_samples_and_garbage(client):
    cfg = client.get("/api/config").json()
    layers = cfg["overlays"][0]["layers"]
    r = client.post("/api/render", json={"source": "sample:series", "layers": layers, "vars": {"maintainerr.delete_in": 3}})
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    r = client.post("/api/render", json={"source": "sample:series", "layers": [{"type": "text"}, 5, None, "x"], "vars": {}})
    assert r.status_code == 200
    assert client.post("/api/render", json={"source": "sample:series"}).status_code == 422


def test_silo_not_set_up(client):
    assert client.get("/api/library").status_code == 502
    assert client.get("/api/check").json()["silo"]["ok"] is False
    assert client.post("/api/test/silo").json()["ok"] is False
    assert client.post("/api/test/nonsense").status_code == 404
    assert client.get("/api/poster/abc").status_code in (404, 502)


def test_run_status_shape(client):
    r = client.get("/api/run").json()
    assert {"running", "log", "summary"} <= set(r)


def test_image_assets(client):
    import io
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGBA", (200, 100), (255, 0, 0, 128)).save(b, "PNG")
    r = client.post("/api/assets", files={"file": ("Net/flix logo!.png", b.getvalue(), "image/png")})
    assert r.status_code == 200, r.text
    name = r.json()["name"]
    assert "/" not in name and name.endswith(".png")
    assert client.get("/api/assets").json()[0] == name  # then the images that ship with Placarrd
    assert client.get(f"/api/assets/{name}").status_code == 200
    layer = {"type": "image", "asset": name, "x": 100, "y": 100, "w": 400, "h": 200, "rotation": 30}
    r = client.post("/api/render", json={"source": "sample:series", "layers": [layer], "vars": {}})
    assert r.status_code == 200
    # hostile names and non-images
    assert client.get("/api/assets/..%2Fconfig.json").status_code == 404
    assert client.post("/api/assets", files={"file": ("x.png", b"not an image", "image/png")}).status_code == 400
    r = client.post("/api/render", json={"source": "sample:series", "layers": [{**layer, "asset": "../config.json"}], "vars": {}})
    assert r.status_code == 200
    assert client.delete(f"/api/assets/{name}").status_code == 200
    assert name not in client.get("/api/assets").json()


def test_export_import_round_trip(client):
    import io
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGBA", (50, 50), (0, 255, 0, 255)).save(b, "PNG")
    name = client.post("/api/assets", files={"file": ("badge.png", b.getvalue(), "image/png")}).json()["name"]
    cfg = client.get("/api/config").json()
    cfg["overlays"][0]["layers"].append({"id": "img1", "type": "image", "asset": name, "x": 0, "y": 0, "w": 50, "h": 50})
    client.put("/api/config", json=cfg)
    exp = client.get(f"/api/export?ids={cfg['overlays'][0]['id']}")
    assert exp.status_code == 200 and "attachment" in exp.headers["content-disposition"]
    data = exp.json()
    assert len(data["overlays"]) == 1 and name in data["assets"]
    r = client.post("/api/import", json=data)
    assert r.status_code == 200, r.text
    imported = r.json()["overlays"][0]
    assert imported["id"] != cfg["overlays"][0]["id"]
    new_asset = [l for l in imported["layers"] if l["type"] == "image"][0]["asset"]
    assert new_asset == name  # the same image is already here, so it's reused rather than copied
    assert client.post("/api/import", json={"nope": 1}).status_code == 400
    assert client.post("/api/import", json={"overlays": ["x", 3]}).status_code == 400
    bad = {"overlays": data["overlays"], "assets": {"../../evil.png": "bm90IGFuIGltYWdl"}}
    assert client.post("/api/import", json=bad).status_code == 200
    assert not list(store.DATA.glob("**/evil*"))
    assert len(client.get("/api/export").json()["overlays"]) == len(cfg["overlays"])


def test_share_codes_sets_and_preview(client):
    import io
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGBA", (40, 40), (0, 0, 255, 255)).save(b, "PNG")
    name = client.post("/api/assets", files={"file": ("logo.png", b.getvalue(), "image/png")}).json()["name"]
    cfg = client.get("/api/config").json()
    a, c, d = cfg["overlays"][0], cfg["overlays"][1], cfg["overlays"][2]
    a["layers"].append({"id": "img1", "type": "image", "asset": name, "x": 0, "y": 0, "w": 40, "h": 40})
    a["show_with"], d["show_with"] = [c["id"], d["id"]], [a["id"]]
    client.put("/api/config", json=cfg)
    # a set of two, in the order asked for; the pair with the overlay left behind is dropped
    r = client.get(f"/api/export?ids={d['id']},{a['id']}&name=Season%20pack&format=code").json()
    assert r["overlays"] == 2 and r["images"] == 1 and r["name"] == "Season pack"
    code = r["code"]
    assert code.startswith("placarrd1:") and r["length"] == len(code)
    f = client.get(f"/api/export?ids={a['id']}&name=Season%20pack")
    assert 'filename="season-pack.placarrd.json"' in f.headers["content-disposition"]
    # preview: nothing is written, images come back inline
    before = sorted(p.name for p in store.assets_dir().iterdir())
    p = client.post("/api/import/preview", json={"code": "  " + code[:30] + "\n" + code[30:] + " "}).json()
    assert p["name"] == "Season pack" and [o["name"] for o in p["overlays"]] == [d["name"], a["name"]]
    assert p["images"][name].startswith("data:image/png;base64,")
    assert sorted(q.name for q in store.assets_dir().iterdir()) == before
    # import only the second one; then both, and the pair between them follows the new ids
    one = client.post("/api/import", json={"code": code, "pick": [1]}).json()["overlays"]
    assert [o["name"] for o in one] == [a["name"]] and one[0]["show_with"] == [] and "index" not in one[0]
    both = client.post("/api/import", json={"code": code}).json()["overlays"]
    assert both[0]["show_with"] == [both[1]["id"]] and both[1]["show_with"] == [both[0]["id"]]
    assert client.post("/api/import", json={"code": code, "pick": [7]}).status_code == 400
    # broken, foreign and future codes say what's wrong
    for bad, says in [(code[:-20], "incomplete"), ("hello", "isn't a Placarrd share code"), ("placarrd9:abc", "newer Placarrd")]:
        r = client.post("/api/import/preview", json={"code": bad})
        assert r.status_code == 400 and says in r.json()["detail"], r.text
    assert client.post("/api/import", json={"placarrd": 99, "overlays": []}).status_code == 400
    # hostile keys never survive
    evil = {"overlays": [{"id": "x", "name": "X", "_src": 1, "layers": [{"type": "image", "asset": "a.png", "_src": "javascript:alert(1)"}]}]}
    got = client.post("/api/import/preview", json=evil).json()["overlays"][0]
    assert "_src" not in got and "_src" not in got["layers"][0] and got["layers"][0]["asset"] is None


def test_optional_login(client, monkeypatch):
    assert client.get("/api/meta").status_code == 200  # open by default
    monkeypatch.setenv("PLACARRD_USERNAME", "admin")
    monkeypatch.setenv("PLACARRD_PASSWORD", "s3cret")
    assert client.get("/api/meta").status_code == 401
    assert client.get("/api/meta", auth=("admin", "wrong")).status_code == 401
    assert client.get("/api/meta", auth=("other", "s3cret")).status_code == 401
    assert client.get("/api/meta", auth=("admin", "s3cret")).status_code == 200
    assert client.get("/", auth=("admin", "s3cret")).status_code == 200


def test_first_apply_arms_the_schedule(client, monkeypatch):
    from app import engine
    monkeypatch.setattr(engine, "run", lambda *a, **k: None)
    assert not client.get("/api/config").json()["schedule"].get("armed")
    client.post("/api/run", json={"dry": True})
    assert not client.get("/api/config").json()["schedule"].get("armed")
    client.post("/api/run", json={"dry": False})
    assert client.get("/api/config").json()["schedule"]["armed"] is True


def test_stale_editor_copy_keeps_schedule_armed(client, monkeypatch):
    from app import engine
    monkeypatch.setattr(engine, "run", lambda *a, **k: None)
    stale = client.get("/api/config").json()          # loaded before the first apply
    client.post("/api/run", json={"dry": False})
    client.put("/api/config", json=stale)
    assert client.get("/api/config").json()["schedule"]["armed"] is True


@pytest.mark.parametrize("path", ["/designer", "/designer/leaving-soon/design", "/library/abc%3A123", "/activity",
                                  "/settings/sonarr", "/setup/silo"])
def test_page_addresses_serve_the_app(client, path):
    # a refresh or a shared link on any page gets the app, which then opens that page
    r = client.get(path)
    assert r.status_code == 200 and "<script src=\"/app.js\">" in r.text


@pytest.mark.parametrize("path", ["/api/nope", "/nope", "/app/main"])
def test_other_missing_paths_stay_404(client, path):
    assert client.get(path).status_code == 404


def test_ui_files_are_revalidated(client):
    for path in ("/", "/app.js", "/app.css"):
        assert client.get(path).headers.get("cache-control") == "no-cache", path
