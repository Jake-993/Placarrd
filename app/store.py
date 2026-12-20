"""Config, state and artwork backups on disk (the /data volume)."""
from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path

from .designs import default_overlays
from .sources import default_source_settings

DATA = Path(os.environ.get("PLACARRD_DATA", "/data"))
SECRET_MASK = "••••••••"
_lock = threading.RLock()


def _p(name: str) -> Path:
    DATA.mkdir(parents=True, exist_ok=True)
    return DATA / name


def _read(name: str, default):
    f = _p(name)
    if f.exists():
        try:
            return json.loads(f.read_text())
        except (json.JSONDecodeError, UnicodeDecodeError):
            import shutil
            import time
            keep = f.with_name(f"{f.stem}.broken-{int(time.time())}{f.suffix}")
            shutil.copy(f, keep)  # never lose a file we couldn't read
            logging.getLogger("placarrd").error("%s was unreadable; kept a copy as %s", name, keep.name)
    return default


def _write(name: str, value) -> None:
    f = _p(name)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=2))
    tmp.replace(f)


def default_config() -> dict:
    src = default_source_settings()
    for key in ("sonarr", "radarr", "tautulli", "tracearr", "maintainerr", "tmdb"):
        url, k = os.environ.get(f"{key.upper()}_URL"), os.environ.get(f"{key.upper()}_API_KEY")
        if url:
            src[key]["url"] = url
        if k:
            src[key]["api_key"] = k
        if url or (key == "tmdb" and k):
            src[key]["enabled"] = True
    return {
        "silo": {"url": os.environ.get("SILO_URL", ""), "api_key": os.environ.get("SILO_API_KEY", ""),
                 "auth_header": "Authorization", "auth_prefix": "Bearer ", "library_id": "",
                 "movies": True, "series": True},
        "sources": src,
        "timezone": os.environ.get("TZ", "UTC"),
        "schedule": {"enabled": True, "time": "04:30", "every_hours": 6},
        "webhooks": {"enabled": True, "token": ""},  # Sonarr/Radarr → Connect → Webhook; token made on first start
        "updates": {"auto_check": True},  # look for a newer version (on GitHub) when the app opens
        "api": {"key": ""},  # the public REST API's key (/api/v1); made on first start
        "overlays": default_overlays(),
        "collections": [],
        "setup_done": False,
        "overlays_chosen": False,
        "coming_soon_added": False,  # set once the wizard's overlay step is done (or skipped)
        "missing_overlay_added": False,  # the Not in library overlay was added once (list collections)
        "palette": ["#E3A33C", "#C9432C", "#3E9C94", "#7A5CC2", "#F2EDE4", "#111111", "#2A2826"],
    }


def load_config() -> dict:
    with _lock:
        cfg = default_config()
        saved = _read("config.json", {})
        if not isinstance(saved, dict):
            saved = {}
        if "setup_done" not in saved and (saved.get("silo") or {}).get("api_key"):
            saved["setup_done"] = True  # set up before the wizard existed
        if not isinstance(saved.get("overlays"), list) or not saved["overlays"]:  # first start: keep the starter overlays (and their ids) on disk
            saved["overlays"] = cfg["overlays"]
            _write("config.json", saved)
        for k, v in saved.items():
            if k == "sources" and isinstance(v, dict):
                for sk, sv in v.items():
                    cfg["sources"].setdefault(sk, {}).update(sv)
            elif isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            elif k in cfg:
                cfg[k] = v
        return cfg


def _secrets(cfg):
    yield cfg["silo"]
    yield from cfg["sources"].values()


def save_config(new: dict) -> dict:
    with _lock:
        cur = load_config()
        pairs = [(new.get("silo", {}), cur["silo"])] + [
            (sec, cur["sources"].get(k, {})) for k, sec in new.get("sources", {}).items()]
        for section, old in pairs:
            if section.get("api_key") == SECRET_MASK:
                section["api_key"] = old.get("api_key", "")
        if isinstance(new.get("webhooks"), dict):
            new["webhooks"]["token"] = cur["webhooks"].get("token", "")  # only "New address" changes it
        new["api"] = {**(new.get("api") if isinstance(new.get("api"), dict) else {}), "key": cur["api"].get("key", "")}  # only "New key" changes it
        if cur.get("schedule", {}).get("armed") and isinstance(new.get("schedule"), dict):
            new["schedule"]["armed"] = True  # a stale copy from the editor can't switch this back off
        _add_coming_soon(new)
        _add_missing_overlay(new)
        _write("config.json", new)
        return load_config()


def _add_coming_soon(cfg: dict) -> None:
    """Installs from before placeholders existed get the Coming soon overlays the
    first time placeholders are switched on. Once only, so deleting them sticks."""
    on = ((cfg.get("sources") or {}).get("placeholders") or {}).get("enabled")
    ovs = cfg.get("overlays")
    if not on or cfg.get("coming_soon_added") or not isinstance(ovs, list):
        return
    cfg["coming_soon_added"] = True
    if not any(str(c.get("field", "")) == "placeholder.release_in" for o in ovs if isinstance(o, dict)
               for c in o.get("conditions") or [] if isinstance(c, dict)):
        from .designs import coming_soon_overlays
        uses = lambda o: isinstance(o, dict) and any(isinstance(c, dict) and c.get("field") == "placeholder.reason"
                                                    and c.get("op") != "missing" for c in o.get("conditions") or [])
        at = max((i + 1 for i, o in enumerate(ovs) if uses(o)), default=0)  # after Not in library, which must win
        cfg["overlays"] = ovs[:at] + coming_soon_overlays() + ovs[at:]


def _add_missing_overlay(cfg: dict) -> None:
    """The first time a list collection makes placeholders for missing titles, their overlay is added
    (once only, so deleting it sticks). It goes first so it wins over Coming soon's bottom band."""
    ovs = cfg.get("overlays")
    if cfg.get("missing_overlay_added") or not isinstance(ovs, list):
        return
    if not any(isinstance(c, dict) and isinstance(c.get("missing"), dict) and c["missing"].get("placeholders") is True
               for c in cfg.get("collections") or []):
        return
    cfg["missing_overlay_added"] = True
    if not any(c.get("field") == "placeholder.reason" and c.get("op") != "missing" for o in ovs if isinstance(o, dict)
               for c in o.get("conditions") or [] if isinstance(c, dict)):
        from .designs import missing_overlay
        cfg["overlays"] = [missing_overlay()] + ovs


def public_config() -> dict:
    cfg = load_config()
    for section in _secrets(cfg):
        if section.get("api_key"):
            section["api_key"] = SECRET_MASK
    if cfg["api"].get("key"):
        cfg["api"]["key"] = SECRET_MASK  # shown on its own in Settings → API
    return cfg


def load_state() -> dict:
    st = _read("state.json", {})
    return st if isinstance(st, dict) else {}


def save_state(state: dict) -> None:
    with _lock:
        _write("state.json", state)


def _safe(content_id: str) -> str:
    """A file name for any id: plain ids stay readable, anything odd gets hashed."""
    import hashlib
    import re
    cid = str(content_id)
    if re.fullmatch(r"[A-Za-z0-9_-]{1,100}", cid):
        return cid
    return "h-" + hashlib.sha1(cid.encode()).hexdigest()


def original_path(content_id: str) -> Path:
    d = _p("originals")
    d.mkdir(exist_ok=True)
    return d / f"{_safe(content_id)}.jpg"


def preview_path(content_id: str) -> Path:
    d = _p("previews")
    d.mkdir(exist_ok=True)
    return d / f"{_safe(content_id)}.jpg"


def assets_dir() -> Path:
    d = _p("assets")
    d.mkdir(exist_ok=True)
    return d


BUILTIN_ASSETS = Path(__file__).resolve().parent / "assets" / "seasonal"


def builtin_assets() -> list[str]:
    """Images that ship with Placarrd (the seasonal pack's decorations)."""
    return sorted(f.name for f in BUILTIN_ASSETS.glob("*.png"))


def asset_path(name: str) -> Path | None:
    """An image by name: the user's own first, then one that ships with Placarrd. None when it's neither
    (or the name tries to reach outside those folders)."""
    if not name or "/" in name or "\\" in name or name.startswith("."):
        return None
    for d in (assets_dir(), BUILTIN_ASSETS):
        f = d / name
        if f.is_file():
            return f
    return None
