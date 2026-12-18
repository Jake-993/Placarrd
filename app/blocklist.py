"""Titles kept out of collections: out of one collection, or out of every one.

Kept in /data/blocklist.json as a list of
  {"id", "title", "year", "kind", "ids": {"tmdb_id", "tvdb_id", "imdb_id", "content_id"}, "scope", "added"}
where scope is "all" or a collection id. A title matches when any of its ids does.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from . import store

FILE = "blocklist.json"
ID_KEYS = ("tmdb_id", "tvdb_id", "imdb_id", "content_id")


def load() -> list[dict]:
    data = store._read(FILE, [])
    return [x for x in data if isinstance(x, dict) and x.get("id")] if isinstance(data, list) else []


def _save(items: list[dict]) -> None:
    with store._lock:
        store._write(FILE, items)


def _ids(x: dict) -> dict:
    src = {**(x.get("ids") if isinstance(x.get("ids"), dict) else {}), **{k: x[k] for k in ID_KEYS if x.get(k)}}
    return {k: str(src[k]) for k in ID_KEYS if src.get(k) not in (None, "", 0)}


def add(item: dict, scope: str) -> dict:
    """Block a title (a list entry or a title on Silo) for scope "all" or one collection id."""
    ids = _ids(item)
    if not ids:
        raise ValueError("That title has no id Placarrd can match on")
    scope = str(scope or "all")
    items = load()
    for x in items:  # already blocked with the same reach: keep the one we have
        if x["scope"] == scope and any(x["ids"].get(k) == v for k, v in ids.items()):
            x["ids"].update(ids)
            _save(items)
            return x
    new = {"id": uuid.uuid4().hex[:10], "title": str(item.get("title") or "").strip() or "Untitled",
           "year": item.get("year"), "kind": item.get("kind"), "ids": ids, "scope": scope,
           "added": datetime.now(timezone.utc).isoformat()}
    _save(items + [new])
    return new


def remove(bid: str) -> bool:
    items = load()
    left = [x for x in items if x["id"] != bid]
    _save(left)
    return len(left) != len(items)


def update(bid: str, scope: str) -> dict | None:
    items = load()
    for x in items:
        if x["id"] == bid:
            x["scope"] = str(scope or "all")
            _save(items)
            return x
    return None


def drop_collection(cid: str) -> None:
    """A collection is gone: its own blocks go with it."""
    items = load()
    left = [x for x in items if x["scope"] != cid]
    if len(left) != len(items):
        _save(left)


class Blocker:
    """Answers "is this title blocked here?" for one collection, quickly."""

    def __init__(self, col_id: str, items: list[dict] | None = None):
        self.keys = set()
        for x in load() if items is None else items:
            if x.get("scope") in ("all", col_id):
                self.keys.update((k, v) for k, v in (x.get("ids") or {}).items())

    def __bool__(self) -> bool:
        return bool(self.keys)

    def blocked(self, *things: dict | None) -> bool:
        """Any of these (a list entry, a Silo row with its ids) blocked?"""
        for t in things:
            if not t:
                continue
            ids = dict(t.get("ids") or {})
            ids.update({k: t[k] for k in ID_KEYS if t.get(k)})
            if any((k, str(v)) in self.keys for k, v in ids.items() if v):
                return True
        return False
