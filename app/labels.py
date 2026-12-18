"""Labels: per-title tags that other programs set through the API.

A label is a name, optional text and an optional expiry, put on one title, for example
"requested" with text "Requested by Sam", or "leaving" with text "Leaving Friday" that
expires on Saturday. Overlays use them like any other source:

    api.labels     list   names of the title's labels            (rule: api.labels contains requested)
    api.text       text   the text of its newest label with text ({api.text} on the poster)
    api.expires_in days   days until its soonest label expires   ({api.expires_in|when})
    api.text.<name>       the text of one label, in templates     ({api.text.requested})

A label targets either one Silo item ("cid:<content id>") or a title by provider id
("movie:tmdb_id:603", "series:tvdb_id:81189"), so a tool that only knows TMDB ids can use it.
Labels live in /data/labels.json. Expired ones are ignored and dropped on the next write.
"""
from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timezone

from . import store

FILE = "labels.json"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_]{0,39}$")
PROVIDERS = {"tmdb": "tmdb_id", "tvdb": "tvdb_id", "imdb": "imdb_id"}
_lock = threading.Lock()
_cache = {"mtime": None, "data": {}}


def _now() -> float:
    return time.time()


def _live(labels: dict, now: float) -> dict:
    return {n: l for n, l in labels.items() if not l.get("expires") or l["expires"] > now}


def load() -> dict:
    """{target: {name: {"text", "expires", "set_at"}}}, expired labels left out."""
    f = store._p(FILE)
    try:
        mtime = f.stat().st_mtime_ns
    except FileNotFoundError:
        return {}
    if _cache["mtime"] != mtime:
        raw = store._read(FILE, {})
        _cache.update(mtime=mtime, data=raw if isinstance(raw, dict) else {})
    now = _now()
    return {t: live for t, ls in _cache["data"].items() if isinstance(ls, dict) and (live := _live(ls, now))}


def stamp():
    """Changes whenever labels change, or a label has expired since the last call
    (to the minute), so cached rows know when to look again."""
    f = store._p(FILE)
    try:
        m = f.stat().st_mtime_ns
    except FileNotFoundError:
        m = None
    return m, int(_now() // 60)


def content_target(content_id: str) -> str:
    return f"cid:{content_id}"


def title_target(kind: str, provider: str, value: str) -> str:
    return f"{kind}:{PROVIDERS[provider]}:{value}"


def put(target: str, name: str, text: str = "", expires: float | None = None) -> dict:
    with _lock:
        data = load()
        label = {"text": text or "", "expires": expires, "set_at": _now()}
        data.setdefault(target, {})[name] = label
        store._write(FILE, data)
        return label


def delete(target: str, name: str | None = None) -> int:
    """Remove one label, or every label on the target. Returns how many went."""
    with _lock:
        data = load()
        cur = data.get(target) or {}
        gone = len(cur) if name is None else int(name in cur)
        if name is None:
            data.pop(target, None)
        else:
            cur.pop(name, None)
            if not cur:
                data.pop(target, None)
        store._write(FILE, data)
        return gone


def for_title(content_id: str, kind: str, ids: dict) -> dict:
    """Every live label on a title, from its Silo id and its provider ids."""
    from .engine import id_keys
    data = load()
    out = {}
    for t in [content_target(content_id)] + id_keys(kind, ids):
        for n, l in (data.get(t) or {}).items():
            if n not in out or (l.get("set_at") or 0) > (out[n].get("set_at") or 0):
                out[n] = l
    return out


def fields(content_id: str, kind: str, ids: dict) -> dict:
    labels = for_title(content_id, kind, ids)
    if not labels:
        return {}
    out = {"api.labels": sorted(labels)}
    with_text = sorted((l for l in labels.values() if l.get("text")), key=lambda l: l.get("set_at") or 0)
    if with_text:
        out["api.text"] = with_text[-1]["text"]
    for n, l in labels.items():
        if l.get("text"):
            out[f"api.text.{n}"] = l["text"]
    exp = [l["expires"] for l in labels.values() if l.get("expires")]
    if exp:
        out["api.expires_in"] = max(0, int((min(exp) - _now()) // 86400))
    return out


def as_rows() -> list[dict]:
    rows = []
    for t, ls in load().items():
        for n, l in ls.items():
            rows.append({"target": t, "name": n, "text": l.get("text") or "", **_times(l)})
    return sorted(rows, key=lambda r: (r["target"], r["name"]))


def _times(l: dict) -> dict:
    iso = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat() if t else None
    return {"expires_at": iso(l.get("expires")), "set_at": iso(l.get("set_at"))}


def describe(name: str, l: dict) -> dict:
    return {"name": name, "text": l.get("text") or "", **_times(l)}
