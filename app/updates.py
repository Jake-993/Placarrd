"""Check GitHub for a newer Placarrd.

Two questions, depending on how this copy was built:
- release images (from a v* tag) and local runs: is there a newer GitHub release?
- :latest images (built from main): has main moved on since this commit?
Nothing is downloaded or installed; the result just says what's out and how to update.
Results are cached so the header badge doesn't hit GitHub's rate limit (60 an hour per IP).
"""
from __future__ import annotations

import re
import threading
import time

import requests

from . import version

API = "https://api.github.com"
CACHE_SECONDS = 6 * 3600
_lock = threading.Lock()
_cache: dict = {}


def _get(path: str):
    r = requests.get(f"{API}{path}", timeout=10, headers={
        "Accept": "application/vnd.github+json", "User-Agent": f"Placarrd/{version.VERSION}"})
    if r.status_code == 404:
        return None
    if r.status_code == 403 and r.headers.get("x-ratelimit-remaining") == "0":
        raise RuntimeError("GitHub's hourly limit for update checks was reached. Try again later.")
    r.raise_for_status()
    return r.json()


def _latest_release(repo: str):
    rel = _get(f"/repos/{repo}/releases/latest")
    if not rel:
        return None
    return {"version": rel.get("tag_name", "").lstrip("vV"), "tag": rel.get("tag_name", ""),
            "name": rel.get("name") or rel.get("tag_name", ""), "url": rel.get("html_url", ""),
            "published": rel.get("published_at", ""), "notes": (rel.get("body") or "")[:4000]}


def _main_status(repo: str, commit: str):
    cmp = _get(f"/repos/{repo}/compare/{commit}...main")
    if not cmp:
        return None  # an unknown commit, e.g. a build from a fork
    commits = cmp.get("commits") or []
    head = commits[-1] if commits else None
    return {"behind_by": int(cmp.get("ahead_by") or 0),  # main is ahead of us by this many
            "status": cmp.get("status", ""), "url": cmp.get("html_url", ""),
            "latest_commit": (head or {}).get("sha", commit), "changes": _changes(commits)}


def _changes(commits: list) -> list:
    """What's new, newest first. Merged pull requests are listed by their titles; the commits
    inside them, and merges of main into a branch, are left out as noise."""
    rows = []
    for c in commits:
        msg = (c.get("commit", {}).get("message") or "").strip()
        first, _, rest = msg.partition("\n")
        pr = re.match(r"Merge pull request #(\d+)", first)
        rows.append({"sha": c.get("sha", "")[:7], "pr": int(pr[1]) if pr else None, "merge": first.startswith("Merge "),
                     "message": (rest.strip().split("\n")[0] or first) if pr else first,
                     "date": c.get("commit", {}).get("committer", {}).get("date", "")})
    prs = [r for r in rows if r["pr"]]
    keep = prs or [r for r in rows if not r["merge"]] or rows
    return [{k: r[k] for k in ("sha", "pr", "message", "date")} for r in reversed(keep)][:20]


def check(force: bool = False) -> dict:
    with _lock:
        if not force and _cache.get("at") and time.time() - _cache["at"] < CACHE_SECONDS:
            return _cache["result"]
        cur = version.info()
        out = {"current": cur, "checked_at": int(time.time()), "latest_release": None, "main": None,
               "update_available": False, "summary": "", "error": ""}
        try:
            rel = _latest_release(cur["repo"])
            out["latest_release"] = rel
            if cur["channel"] == "main" and cur["commit"]:
                out["main"] = _main_status(cur["repo"], cur["commit"])
            if out["main"] and out["main"]["behind_by"] > 0:
                n = len(out["main"]["changes"]) or out["main"]["behind_by"]
                out["update_available"] = True
                out["summary"] = f"{n} new change{'s' if n != 1 else ''} since this build."
            elif rel and version.newer(rel["version"], cur["version"]) and cur["channel"] != "main":
                out["update_available"] = True
                out["summary"] = f"Version {rel['version']} is out."
            else:
                out["summary"] = "You're on the latest version."
        except Exception as e:
            out["error"] = str(e) if isinstance(e, RuntimeError) else f"Couldn't reach GitHub: {type(e).__name__}"
            out["summary"] = "Couldn't check for updates."
        _cache.update(at=time.time(), result=out)
        return out
