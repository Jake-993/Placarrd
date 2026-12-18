"""Versioning and the update check (GitHub is faked)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient  # noqa: E402

from app import main, store, updates, version  # noqa: E402


def test_version_order():
    assert version.newer("1.1.0", "1.0.0")
    assert version.newer("v1.10.0", "1.9.3")
    assert version.newer("1.0.0", "1.0.0-beta.2")
    assert not version.newer("1.0", "1.0.0")
    assert not version.newer("0.9.9", "1.0.0")


class Fake:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def __call__(self, url, **kw):
        self.calls.append(url)
        for part, (code, body) in self.routes.items():
            if part in url:
                return Resp(code, body)
        return Resp(404, {})


class Resp:
    def __init__(self, code, body):
        self.status_code, self._body, self.headers = code, body, {}

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


@pytest.fixture
def gh(monkeypatch):
    updates._cache.clear()

    def setup(routes, channel="dev", commit=""):
        fake = Fake(routes)
        monkeypatch.setattr(updates.requests, "get", fake)
        monkeypatch.setattr(version, "CHANNEL", channel)
        monkeypatch.setattr(version, "COMMIT", commit)
        return fake
    return setup


REL = {"tag_name": "v9.0.0", "name": "Placarrd v9.0.0", "html_url": "https://github.com/x/y/releases/v9.0.0", "body": "- Big things"}


def test_newer_release(gh):
    gh({"/releases/latest": (200, REL)}, channel="release")
    r = updates.check()
    assert r["update_available"] and r["latest_release"]["version"] == "9.0.0" and "9.0.0" in r["summary"]


def test_up_to_date_release(gh):
    gh({"/releases/latest": (200, {**REL, "tag_name": f"v{version.VERSION}"})}, channel="release")
    assert not updates.check()["update_available"]


def test_no_releases_yet(gh):
    gh({}, channel="dev")
    r = updates.check()
    assert not r["update_available"] and not r["error"] and r["latest_release"] is None


def test_main_build_behind(gh):
    commits = [{"sha": f"{i:040d}", "commit": {"message": f"Change {i}\n\nbody", "committer": {"date": "2026-12-18T10:00:00Z"}}} for i in range(3)]
    gh({"/releases/latest": (404, {}), "/compare/abc123...main": (200, {"ahead_by": 3, "status": "ahead", "commits": commits, "html_url": "u"})},
       channel="main", commit="abc123")
    r = updates.check()
    assert r["update_available"] and r["main"]["behind_by"] == 3
    assert r["main"]["changes"][0]["message"] == "Change 2"  # newest first, first line only


def test_changes_list_pull_requests():
    c = lambda sha, msg: {"sha": sha * 40, "commit": {"message": msg, "committer": {"date": ""}}}
    rows = updates._changes([c("a", "Add a thing"), c("b", "Merge remote-tracking branch 'origin/main' into x"),
                             c("c", "Merge pull request #12 from someone/branch\n\nRedesign settings"), c("d", "Fix a typo")])
    assert rows == [{"sha": "c" * 7, "pr": 12, "message": "Redesign settings", "date": ""}]


def test_main_build_current(gh):
    gh({"/compare/abc123...main": (200, {"ahead_by": 0, "status": "identical", "commits": []}), "/releases/latest": (200, REL)},
       channel="main", commit="abc123")
    assert not updates.check()["update_available"]  # main builds follow main, not releases


def test_cached_unless_forced(gh):
    fake = gh({"/releases/latest": (200, REL)})
    updates.check(); updates.check()
    assert len(fake.calls) == 1
    updates.check(force=True)
    assert len(fake.calls) == 2


def test_github_down(gh, monkeypatch):
    gh({})
    def boom(*a, **k):
        raise ConnectionError("no route")
    monkeypatch.setattr(updates.requests, "get", boom)
    r = updates.check()
    assert r["error"] and not r["update_available"]


def test_api(gh, tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DATA", tmp_path)
    gh({"/releases/latest": (200, REL)})
    c = TestClient(main.app)
    assert c.get("/api/version").json()["version"] == version.VERSION
    assert c.get("/api/updates?force=true").json()["update_available"]
    assert c.get("/api/config").json()["updates"]["auto_check"] is True


def test_public_api(gh, tmp_path, monkeypatch):
    from app import api as public
    monkeypatch.setattr(store, "DATA", tmp_path)
    monkeypatch.delenv("PLACARRD_API_KEY", raising=False)
    gh({"/releases/latest": (200, REL)})
    c = TestClient(main.app)
    assert c.get("/api/v1/version").status_code == 401
    c.headers["X-Api-Key"] = public.ensure_key()
    assert c.get("/api/v1/version").json()["version"] == version.VERSION
    r = c.get("/api/v1/updates?force=true").json()
    assert r["update_available"] and r["latest_release"]["version"] == "9.0.0"
