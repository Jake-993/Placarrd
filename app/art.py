"""Posters for titles that aren't on Silo yet, so previews can show the real artwork.

Tries TMDB (when a TMDB key is set), then Radarr or Sonarr's lookup. Found posters are kept,
resized, in /data/art; misses are remembered for a day so a preview doesn't keep asking.
"""
from __future__ import annotations

import io
import logging
import re
import time

from . import store
from .sources import _session

log = logging.getLogger("placarrd.art")

WIDTH = 300
MISS_TTL = 86400
_misses: dict[str, float] = {}


def _key(kind: str, ids: dict) -> str | None:
    for k in ("tmdb_id", "tvdb_id", "imdb_id"):
        v = ids.get(k)
        if v and re.fullmatch(r"[A-Za-z0-9]+", str(v)):
            return f"{'movie' if kind == 'movie' else 'series'}-{k.split('_')[0]}-{v}"
    return None


def _path(key: str):
    d = store.DATA / "art"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{key}.jpg"


def _tmdb_url(cfg: dict, kind: str, ids: dict) -> str | None:
    c = (cfg.get("sources") or {}).get("tmdb") or {}
    key = c.get("api_key") or ""
    if not key:
        return None
    s = _session({"Authorization": f"Bearer {key}"} if len(key) > 40 else {})
    base = (c.get("base_url") or "https://api.themoviedb.org").rstrip("/")
    auth = {} if len(key) > 40 else {"api_key": key}
    media = "movie" if kind == "movie" else "tv"
    path = None
    if ids.get("tmdb_id"):
        r = s.get(f"{base}/3/{media}/{ids['tmdb_id']}", params=auth, timeout=10)
        if r.ok:
            path = r.json().get("poster_path")
    else:
        for k, src in (("imdb_id", "imdb_id"), ("tvdb_id", "tvdb_id")):
            if ids.get(k):
                r = s.get(f"{base}/3/find/{ids[k]}", params={**auth, "external_source": src}, timeout=10)
                if r.ok:
                    hits = r.json().get(f"{media}_results") or []
                    path = hits[0].get("poster_path") if hits else None
                break
    return f"https://image.tmdb.org/t/p/w342{path}" if path else None


def _arr_url(cfg: dict, kind: str, ids: dict, title: str = "", year=None) -> str | None:
    from . import missing
    conf = missing.arr(cfg, kind)
    if not conf:
        return None
    found = missing.Arr(conf, kind).lookup({**ids, "title": title, "year": year})
    for img in (found or {}).get("images") or []:
        if img.get("coverType") == "poster" and (img.get("remoteUrl") or img.get("url", "").startswith("http")):
            return img.get("remoteUrl") or img["url"]
    return None


def poster(cfg: dict, kind: str, ids: dict, title: str = "", year=None) -> bytes | None:
    """A JPEG poster for the title, or None if nothing has one."""
    key = _key(kind, ids)
    if not key:
        return None
    p = _path(key)
    if p.exists():
        return p.read_bytes()
    if time.time() - _misses.get(key, 0) < MISS_TTL:
        return None
    url = None
    for find in (_tmdb_url, _arr_url):
        try:
            url = find(cfg, kind, ids) if find is _tmdb_url else find(cfg, kind, ids, title, year)
        except Exception as e:  # a source being down just means no poster yet
            log.info("poster for %s: %s", key, e)
        if url:
            break
    if not url:
        _misses[key] = time.time()
        return None
    try:
        r = _session({}).get(url, timeout=15)
        r.raise_for_status()
        from PIL import Image
        img = Image.open(io.BytesIO(r.content)).convert("RGB")
        if img.width > WIDTH:
            img = img.resize((WIDTH, round(img.height * WIDTH / img.width)), Image.LANCZOS)
        out = io.BytesIO()
        img.save(out, "JPEG", quality=85)
    except Exception as e:
        log.info("poster for %s: %s", key, e)
        _misses[key] = time.time()
        return None
    p.write_bytes(out.getvalue())
    return out.getvalue()
