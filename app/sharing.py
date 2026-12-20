"""Sharing overlays with other Placarrd users.

A set of overlays travels either as a `.placarrd.json` file or as a share code: the same file, compressed
and written as one line of text that can be pasted into a chat or a forum post. Both carry the images the
overlays use. Reading one back never trusts it: images are re-encoded, names are cleaned, ids are new and
"Shows with" pairs are kept only between overlays in the same set.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import io
import json
import re
import uuid
import zlib
from datetime import datetime, timezone
from pathlib import Path

from . import store, version

FORMAT = 1
CODE_PREFIX = "placarrd1:"
MAX_BYTES = 8 * 1024 * 1024  # a file, a decoded code or a download: far above any real set of overlays
ASSET_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,80}\.png$")


class ShareError(ValueError):
    """A file, code or link that can't be read. The message is shown to the user as it is."""


# ---------------------------------------------------------------- export
def bundle(overlays: list[dict], ids: list[str] | None = None, name: str = "") -> dict:
    """The overlays picked by id (all of them when none are given) plus the images they use."""
    want = [i for i in ids or [] if i]
    ovs = [o for o in overlays if o["id"] in want] if want else list(overlays)
    if want:  # keep the order they were asked for, which is the order the dialog shows
        ovs.sort(key=lambda o: want.index(o["id"]))
    inside = {o["id"] for o in ovs}
    out, assets = [], {}
    for o in ovs:
        o = json.loads(json.dumps(o))
        o["show_with"] = [x for x in o.get("show_with") or [] if x in inside]  # pairs with overlays left behind go
        for l in o.get("layers") or []:
            a = l.get("asset")
            f = store.assets_dir() / str(a or "")  # built-in images (the seasonal pack's) aren't sent: every install has them
            if l.get("type") == "image" and a and ASSET_RE.match(a) and f.exists():
                assets[a] = base64.b64encode(f.read_bytes()).decode()
        out.append(o)
    name = str(name or "").strip()[:80] or (out[0]["name"] if len(out) == 1 else "Placarrd overlays")
    return {"placarrd": FORMAT, "name": name, "version": version.VERSION,
            "exported": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "overlays": out, "assets": assets}


def file_name(b: dict) -> str:
    stem = re.sub(r"[^A-Za-z0-9-]+", "-", b.get("name") or "").strip("-").lower()[:60] or "placarrd-overlays"
    return f"{stem}.placarrd.json"


def to_code(b: dict) -> str:
    raw = json.dumps(b, separators=(",", ":"), ensure_ascii=False).encode()
    return CODE_PREFIX + base64.urlsafe_b64encode(zlib.compress(raw, 9)).decode().rstrip("=")


# ---------------------------------------------------------------- reading a file, code or link
def from_code(text: str) -> dict:
    s = re.sub(r"\s+", "", str(text or ""))
    if s.lower().startswith(CODE_PREFIX):
        s = s[len(CODE_PREFIX):]
    elif re.match(r"^placarrd\d+:", s, re.I):
        raise ShareError("That share code is from a newer Placarrd. Update Placarrd to import it.")
    else:
        raise ShareError(f"That isn't a Placarrd share code. Codes start with {CODE_PREFIX}")
    try:
        packed = base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
        d = zlib.decompressobj()
        raw = d.decompress(packed, MAX_BYTES)
        if d.unconsumed_tail:
            raise ShareError("That share code is too big")
        return check(json.loads(raw))
    except ShareError:
        raise
    except (binascii.Error, zlib.error, ValueError):
        raise ShareError("That share code is incomplete. Make sure you copied all of it.")


def from_url(url: str) -> dict:
    import requests
    url = str(url or "").strip()
    if not re.match(r"^https?://", url, re.I):
        raise ShareError("Links must start with http:// or https://")
    m = re.match(r"^https://gist\.github\.com/([^/]+/)?([0-9a-f]+)/?$", url)
    if m:  # a gist's page: its raw file is what we want
        url = f"https://gist.githubusercontent.com/{m.group(1) or ''}{m.group(2)}/raw"
    try:
        with requests.get(url, timeout=20, stream=True) as r:
            r.raise_for_status()
            raw = r.raw.read(MAX_BYTES + 1, decode_content=True)
    except requests.RequestException as e:
        raise ShareError(f"Couldn't download that link ({e.__class__.__name__})")
    if len(raw) > MAX_BYTES:
        raise ShareError("That file is too big")
    text = raw.decode("utf-8", "replace").strip()
    if text.lower().startswith("placarrd"):  # a page holding just a share code
        return from_code(text)
    try:
        return check(json.loads(text))
    except ValueError:
        raise ShareError("That link isn't a Placarrd file or share code")


def check(b) -> dict:
    if not isinstance(b, dict) or not isinstance(b.get("overlays"), list):
        raise ShareError("That file isn't a Placarrd export")
    if isinstance(b.get("placarrd"), int) and b["placarrd"] > FORMAT:
        raise ShareError("That file is from a newer Placarrd. Update Placarrd to import it.")
    return b


def read(body) -> tuple[dict, list[int] | None]:
    """Whatever the designer or the API sent: an export file itself, {"code": ...}, {"url": ...} or
    {"file": ...}, each optionally with "pick", the positions of the overlays to keep."""
    if isinstance(body, str):
        body = {"url": body} if re.match(r"^https?://", body.strip(), re.I) else {"code": body}
    if not isinstance(body, dict):
        raise ShareError("That file isn't a Placarrd export")
    pick = body.get("pick")
    pick = [int(i) for i in pick if isinstance(i, int) and not isinstance(i, bool)] if isinstance(pick, list) else None
    if isinstance(body.get("code"), str):
        text = body["code"].strip()
        b = from_url(text) if re.match(r"^https?://", text, re.I) else from_code(text)
    elif isinstance(body.get("url"), str):
        b = from_url(body["url"])
    elif isinstance(body.get("file"), dict):
        b = check(body["file"])
    else:
        b = check(body)
    return b, pick


# ---------------------------------------------------------------- unpacking
def _png(b64) -> bytes | None:
    from PIL import Image
    try:
        im = Image.open(io.BytesIO(base64.b64decode(b64, validate=False)))
        im.load()
        out = io.BytesIO()
        im.convert("RGBA").save(out, "PNG")
        return out.getvalue()
    except Exception:
        return None


def _place(name: str, data: bytes) -> str:
    """Saves an image under a clean name, reusing an identical one already there."""
    d = store.assets_dir()
    digest = hashlib.sha256(data).digest()
    for f in d.glob("*.png"):
        if f.stat().st_size == len(data) and hashlib.sha256(f.read_bytes()).digest() == digest:
            return f.name
    stem = re.sub(r"[^A-Za-z0-9 _.-]", "", Path(str(name)).stem).strip(" .")[:60] or "image"
    new, n = f"{stem}.png", 2
    while (d / new).exists():
        new, n = f"{stem}-{n}.png", n + 1
    (d / new).write_bytes(data)
    return new


def unpack(b: dict, pick: list[int] | None = None, save: bool = True) -> dict:
    """The overlays in a shared set, ready to add: new ids, cleaned layers, images saved (or, when save is
    false, returned as data: URLs for a preview, with nothing written)."""
    rows = [(i, o) for i, o in enumerate(b["overlays"]) if isinstance(o, dict) and isinstance(o.get("layers"), list)]
    if pick is not None:
        rows = [(i, o) for i, o in rows if i in set(pick)]
    if not rows:
        raise ShareError("No overlays in that file" if pick is None else "Pick at least one overlay to import")
    used = {l.get("asset") for _, o in rows for l in o["layers"] if isinstance(l, dict) and l.get("type") == "image"}
    renamed, previews = {}, {}
    src = b.get("assets") if isinstance(b.get("assets"), dict) else {}
    for name, b64 in src.items():
        if name not in used or not isinstance(b64, str):
            continue
        data = _png(b64)
        if data is None:
            continue
        if save:
            renamed[name] = _place(name, data)
        else:
            previews[name] = "data:image/png;base64," + base64.b64encode(data).decode()
    ids = {str(o.get("id")): uuid.uuid4().hex[:8] for _, o in rows}
    out = []
    for i, o in rows:
        o = {k: v for k, v in o.items() if not str(k).startswith("_")}
        o["id"] = ids[str(o.get("id"))]
        o["show_with"] = [ids[str(x)] for x in o.get("show_with") or [] if str(x) in ids and ids[str(x)] != o["id"]]
        layers = []
        for l in o["layers"]:
            if not isinstance(l, dict):
                continue
            l = {k: v for k, v in l.items() if not str(k).startswith("_")}
            l["id"] = uuid.uuid4().hex[:8]
            if l.get("type") == "image":
                a = l.get("asset")
                l["asset"] = renamed.get(a, a) if save else (a if a in previews or a in store.builtin_assets() else None)
            layers.append(l)
        o["layers"] = layers
        if not save:
            o["index"] = i  # its place in the file, for "pick"
        out.append(o)
    res = {"name": str(b.get("name") or "")[:80], "overlays": out, "assets": sorted(set(renamed.values()))}
    if not save:
        res["images"] = previews
    return res
