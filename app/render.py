"""Server-side renderer for overlay designs.

A design is a list of layers in a 1000 x 1500 canvas (same space the editor
uses). Shapes are drawn with cairo for clean antialiasing; text is drawn with
Pillow using the same fonts the editor loads, so the uploaded poster matches
what you see in the editor.
"""
from __future__ import annotations

import io
import math
import re
from functools import lru_cache
from pathlib import Path

import cairocffi as cairo
import numpy as np
from PIL import Image, ImageFont

CANVAS_W, CANVAS_H = 1000, 1500
FONT_DIR = Path(__file__).resolve().parent.parent / "fonts"
CAP_HEIGHT = {"inter": 0.727, "narrow": 0.716}

FONTS = {
    ("inter", 600): "Inter-SemiBold.otf",
    ("inter", 800): "Inter-ExtraBold.otf",
    ("inter", 900): "Inter-Black.otf",
    ("narrow", 700): "LiberationSansNarrow-Bold.ttf",
}


def font_file(family: str, weight: int) -> Path:
    family = family if family in ("inter", "narrow") else "inter"
    if family == "narrow":
        return FONT_DIR / FONTS[("narrow", 700)]
    options = [w for (f, w) in FONTS if f == "inter"]
    best = min(options, key=lambda w: abs(w - int(weight or 800)))
    return FONT_DIR / FONTS[("inter", best)]


@lru_cache(maxsize=256)
def load_font(family: str, weight: int, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(font_file(family, weight)), max(1, size))


def hex_rgba(value: str | None, alpha: float = 1.0) -> tuple[float, float, float, float]:
    v = str(value or "#000000").strip().lstrip("#")
    if len(v) in (3, 4):
        v = "".join(c * 2 for c in v)
    try:
        r, g, b = (int(v[i:i + 2], 16) / 255 for i in (0, 2, 4))
        a = alpha * (int(v[6:8], 16) / 255 if len(v) == 8 else 1.0)
    except ValueError:
        return 0.0, 0.0, 0.0, 0.0  # unreadable colour: draw nothing rather than fail the run
    return r, g, b, a


_CONTROL = {i: " " for i in range(32)}
_NUM_KEYS = {"x": 0, "y": 0, "w": 100, "h": 100, "rotation": 0, "opacity": 1, "radius": 0, "stroke_width": 0,
             "font_size": 60, "letter_spacing": 0, "padding": 0, "from_opacity": 0, "to_opacity": 0.85}


def _num(v, default):
    try:
        f = float(v)
        return f if f == f and abs(f) != float("inf") else default
    except (TypeError, ValueError):
        return default


def clean_layer(layer: dict) -> dict:
    """Coerce a layer from config into safe values, whatever was typed or hand-edited."""
    l = dict(layer)
    for k, d in _NUM_KEYS.items():
        l[k] = _num(l.get(k, d), d)
    if l["w"] < 0:
        l["x"], l["w"] = l["x"] + l["w"], -l["w"]
    if l["h"] < 0:
        l["y"], l["h"] = l["y"] + l["h"], -l["h"]
    l["opacity"] = min(1.0, max(0.0, l["opacity"]))
    l["from_opacity"] = min(1.0, max(0.0, l["from_opacity"]))
    l["to_opacity"] = min(1.0, max(0.0, l["to_opacity"]))
    l["font_size"] = min(1500.0, max(1.0, l["font_size"]))
    l["stroke_width"] = max(0.0, l["stroke_width"])
    l["radius"] = max(0.0, l["radius"])
    l["font"] = l.get("font") if l.get("font") in ("inter", "narrow") else "inter"
    l["font_weight"] = int(_num(l.get("font_weight"), 800))
    return l


def fill_template(text: str, vars: dict) -> str:
    from .sources import TYPES
    from .templating import fill
    return fill(text, vars or {}, TYPES)


# --------------------------------------------------------------------------
# text measurement shared by renderer (the editor mirrors this logic in JS)
# --------------------------------------------------------------------------
def text_width(text: str, font: ImageFont.FreeTypeFont, spacing: float) -> float:
    if not text:
        return 0.0
    return sum(font.getlength(ch) for ch in text) + spacing * (len(text) - 1)


def fitted_size(layer: dict, text: str) -> float:
    size = float(layer.get("font_size", 60))
    if not layer.get("fit", True):
        return size
    family, weight = layer.get("font", "inter"), int(layer.get("font_weight", 800))
    pad = float(layer.get("padding", 0))
    avail = max(10.0, float(layer.get("w", 100)) - 2 * pad)
    if not text:
        return size
    for _ in range(40):
        f = load_font(family, weight, int(round(size * 4)))  # measure at 4x for precision
        tracking = float(layer.get("letter_spacing", 0)) * size / 1000.0
        w = text_width(text, f, tracking * 4) / 4
        if w <= avail or size <= 8:
            break
        size *= max(0.6, avail / w * 0.995)
    return size


# --------------------------------------------------------------------------
# drawing
# --------------------------------------------------------------------------
def _cairo_to_pil(surface: cairo.ImageSurface) -> Image.Image:
    w, h = surface.get_width(), surface.get_height()
    buf = np.frombuffer(surface.get_data(), dtype=np.uint8).reshape(h, surface.get_stride() // 4, 4)[:, :w]
    bgra = buf.astype(np.uint16)
    a = bgra[..., 3:4]
    rgb = np.where(a > 0, (bgra[..., :3] * 255 + a // 2) // np.maximum(a, 1), 0)
    rgba = np.concatenate([rgb[..., ::-1], a], axis=2).clip(0, 255).astype(np.uint8)
    return Image.fromarray(rgba)


def _bbox(cx: float, cy: float, w: float, h: float, rot: float, margin: float, W: int, H: int):
    """Integer box around a (rotated) rectangle, or None when it's off the canvas."""
    a = math.radians(rot or 0)
    hw = (abs(w * math.cos(a)) + abs(h * math.sin(a))) / 2 + margin
    hh = (abs(w * math.sin(a)) + abs(h * math.cos(a))) / 2 + margin
    x0, y0 = math.floor(cx - hw), math.floor(cy - hh)
    x1, y1 = math.ceil(cx + hw), math.ceil(cy + hh)
    if x1 <= 0 or y1 <= 0 or x0 >= W or y0 >= H:
        return None
    return x0, y0, x1, y1


def _composite(out: Image.Image, img: Image.Image, x0: int, y0: int, opacity: float) -> Image.Image:
    if opacity < 1:
        img.putalpha(img.getchannel("A").point(lambda v: int(v * opacity)))
    # crop the parts hanging off the poster (alpha_composite needs a positive offset)
    cx0, cy0 = max(0, -x0), max(0, -y0)
    cx1 = min(img.width, out.width - x0)
    cy1 = min(img.height, out.height - y0)
    if cx1 <= cx0 or cy1 <= cy0:
        return out
    out.alpha_composite(img, (max(0, x0), max(0, y0)), (cx0, cy0, cx1, cy1))
    return out


def _shape_layer(layer: dict, W: int, H: int, sx: float, sy: float):
    x, y = layer["x"] * sx, layer["y"] * sy
    w, h = layer["w"] * sx, layer["h"] * sy
    cx, cy = x + w / 2, y + h / 2
    rot = layer.get("rotation", 0) or 0
    box = _bbox(cx, cy, w, h, rot, layer["stroke_width"] * sx + 2, W, H)
    if not box:
        return None
    x0, y0, x1, y1 = box
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, x1 - x0, y1 - y0)
    ctx = cairo.Context(surf)
    ctx.translate(cx - x0, cy - y0)
    ctx.rotate(math.radians(rot))
    ctx.translate(-w / 2, -h / 2)

    kind = layer["type"]
    if kind == "rect":
        r = min(layer["radius"] * sx, w / 2, h / 2)
        if r > 0:
            ctx.new_sub_path()
            ctx.arc(w - r, r, r, -math.pi / 2, 0)
            ctx.arc(w - r, h - r, r, 0, math.pi / 2)
            ctx.arc(r, h - r, r, math.pi / 2, math.pi)
            ctx.arc(r, r, r, math.pi, 1.5 * math.pi)
            ctx.close_path()
        else:
            ctx.rectangle(0, 0, w, h)
    elif kind == "ellipse":
        ctx.save()
        ctx.translate(w / 2, h / 2)
        ctx.scale(max(w, 0.01) / 2, max(h, 0.01) / 2)
        ctx.arc(0, 0, 1, 0, 2 * math.pi)
        ctx.restore()
    elif kind == "gradient":
        ctx.rectangle(0, 0, w, h)
        grad = cairo.LinearGradient(0, 0, w, 0) if layer.get("direction") == "horizontal" else cairo.LinearGradient(0, 0, 0, h)
        col = layer.get("fill", "#000000")
        grad.add_color_stop_rgba(0, *hex_rgba(col, layer["from_opacity"]))
        grad.add_color_stop_rgba(1, *hex_rgba(col, layer["to_opacity"]))
        ctx.set_source(grad)
        ctx.fill()
        return _cairo_to_pil(surf), x0, y0

    path = ctx.copy_path()
    if layer.get("fill") and layer.get("fill_enabled", True):
        ctx.set_source_rgba(*hex_rgba(layer["fill"]))
        ctx.fill()
    sw = layer["stroke_width"]
    if sw > 0 and layer.get("stroke"):
        ctx.new_path()
        ctx.append_path(path)
        ctx.set_line_width(sw * sx)
        ctx.set_source_rgba(*hex_rgba(layer["stroke"]))
        ctx.stroke()
    return _cairo_to_pil(surf), x0, y0


@lru_cache(maxsize=64)
def _asset(name: str, mtime: float) -> Image.Image | None:
    from .store import assets_dir
    try:
        return Image.open(assets_dir() / name).convert("RGBA")
    except Exception:
        return None


def _image_layer(layer: dict, W: int, H: int, sx: float, sy: float):
    from .store import assets_dir
    name = str(layer.get("asset") or "")
    f = assets_dir() / name
    if not name or "/" in name or "\\" in name or not f.exists():
        return None
    src = _asset(name, f.stat().st_mtime)
    if src is None:
        return None
    x, y = layer["x"] * sx, layer["y"] * sy
    w, h = max(1, round(layer["w"] * sx)), max(1, round(layer["h"] * sy))
    if layer.get("fit_mode", "contain") == "contain":  # keep the image's shape inside the box
        k = min(w / src.width, h / src.height)
        iw, ih = max(1, round(src.width * k)), max(1, round(src.height * k))
    else:
        iw, ih = w, h
    img = src.resize((iw, ih), Image.LANCZOS)
    cx, cy = x + w / 2, y + h / 2
    rot = layer.get("rotation", 0) or 0
    if rot:
        img = img.rotate(-rot, expand=True, resample=Image.BICUBIC)
    return img, round(cx - img.width / 2), round(cy - img.height / 2)


def _text_layer(layer: dict, W: int, H: int, sx: float, sy: float, vars: dict):
    from PIL import ImageDraw

    text = (layer.get("text", "") if layer.get("prefilled") else fill_template(layer.get("text", ""), vars)).translate(_CONTROL)
    if layer.get("uppercase", True):
        text = text.upper()
    if not text.strip():
        return None
    family, weight = layer["font"], layer["font_weight"]
    size_px = fitted_size(layer, text) * sx
    font = load_font(family, weight, max(1, int(round(size_px))))
    tracking = layer["letter_spacing"] * size_px / 1000.0

    x, y = layer["x"] * sx, layer["y"] * sy
    w, h = layer["w"] * sx, layer["h"] * sy
    cx, cy = x + w / 2, y + h / 2
    pad = layer["padding"] * sx
    tw = text_width(text, font, tracking)
    align = layer.get("align", "center")
    tx = x + pad if align == "left" else x + w - pad - tw if align == "right" else x + (w - tw) / 2
    baseline = cy + CAP_HEIGHT.get(family, 0.72) * size_px / 2

    # a square around the box centre, big enough for the text however it's rotated
    span = max(w, abs(tx - cx) * 2 + tw * 2, size_px * 2) + h + 8
    half = int(math.ceil(math.hypot(span, h + size_px) / 2))
    x0, y0 = int(math.floor(cx)) - half, int(math.floor(cy)) - half
    if x0 >= W or y0 >= H or x0 + 2 * half <= 0 or y0 + 2 * half <= 0:
        return None
    img = Image.new("RGBA", (2 * half, 2 * half), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    r, g, b, a = hex_rgba(layer.get("color", "#ffffff"))
    fill = (int(r * 255), int(g * 255), int(b * 255), int(a * 255))
    cur = tx - x0
    for ch in text:
        d.text((cur, baseline - y0), ch, font=font, fill=fill, anchor="ls")
        cur += font.getlength(ch) + tracking
    rot = layer.get("rotation", 0) or 0
    if rot:
        img = img.rotate(-rot, center=(cx - x0, cy - y0), resample=Image.BICUBIC)
    return img, x0, y0


def hug_layers(layers: list, vars: dict) -> list:
    """Shapes set to hug a label shrink to fit that label's text (their own width is the most they grow to).
    The editor mirrors this in app.js (hugged)."""
    texts = {l.get("id"): l for l in layers if isinstance(l, dict) and l.get("type") == "text"}
    out = []
    for layer in layers:
        t = texts.get(layer.get("hug")) if isinstance(layer, dict) and layer.get("type") in ("rect", "ellipse") else None
        if t is None:
            out.append(layer)
            continue
        r, t = clean_layer(layer), clean_layer(t)
        text = fill_template(t.get("text", ""), vars).translate(_CONTROL)
        if t.get("uppercase", True):
            text = text.upper()
        if not text.strip():
            out.append({**layer, "visible": False})
            continue
        size = fitted_size(t, text)
        f = load_font(t["font"], t["font_weight"], int(round(size * 4)))
        tw = text_width(text, f, t["letter_spacing"] * size / 1000.0 * 4) / 4
        w = min(r["w"], tw + 2 * t["padding"])
        align = t.get("align", "center")
        x = t["x"] if align == "left" else t["x"] + t["w"] - w if align == "right" else t["x"] + (t["w"] - w) / 2
        out.append({**layer, "x": x, "w": w})
    return out


def render_layers(base: Image.Image, layers: list[dict], vars: dict | None = None) -> Image.Image:
    out = base.convert("RGBA")
    W, H = out.size
    sx, sy = W / CANVAS_W, H / CANVAS_H
    layers = hug_layers([l for l in layers if isinstance(l, dict)], vars or {})
    for layer in layers:
        if not isinstance(layer, dict) or not layer.get("visible", True):
            continue
        if layer.get("type") not in ("text", "rect", "ellipse", "gradient", "image"):
            continue
        layer = clean_layer(layer)
        if layer["w"] <= 0 or layer["h"] <= 0:
            continue
        kind = layer["type"]
        got = (_text_layer(layer, W, H, sx, sy, vars or {}) if kind == "text"
               else _image_layer(layer, W, H, sx, sy) if kind == "image" else _shape_layer(layer, W, H, sx, sy))
        if got:
            _composite(out, got[0], got[1], got[2], layer["opacity"])
    return out


def crop_2x3(img: Image.Image) -> Image.Image:
    """The middle of a poster at exactly 2:3 (most already are)."""
    img = img.convert("RGB")
    w, h = img.size
    target = 2 / 3
    if abs(w / h - target) > 0.01:
        if w / h > target:
            nw = int(h * target)
            img = img.crop(((w - nw) // 2, 0, (w - nw) // 2 + nw, h))
        else:
            nh = int(w / target)
            img = img.crop((0, (h - nh) // 2, w, (h - nh) // 2 + nh))
    return img


def normalise_poster(img: Image.Image, width: int = 1000) -> Image.Image:
    """Crop/resize to a clean 2:3 poster so designs land where you placed them."""
    img = crop_2x3(img)
    out_w = max(width, min(img.size[0], 2000))
    return img.resize((out_w, int(out_w * 1.5)), Image.LANCZOS)


# --------------------------------------------------------------------------
# border: a frame round a smaller poster, with text above and below it
# --------------------------------------------------------------------------
_HEX = re.compile(r"#[0-9a-fA-F]{6}")
MIN_POSTER_H = 750  # the poster keeps at least half the canvas height, however much text there is
BORDER_TEXT = {"font": "narrow", "font_weight": 700, "font_size": 100, "color": "#F2EDE4", "align": "center",
               "uppercase": True, "letter_spacing": 10, "line_gap": 0.3, "padding": 36}


def _hex(v, default: str) -> str:
    return v.upper() if isinstance(v, str) and _HEX.fullmatch(v) else default


def border_section(raw) -> dict:
    """One text box of a border (top or bottom), coerced to safe values. lines[i] styles line i of the text."""
    raw = raw if isinstance(raw, dict) else {}
    sec = {**BORDER_TEXT, **{k: raw[k] for k in BORDER_TEXT if k in raw}}
    sec["text"] = str(raw.get("text") or "")
    sec["font"] = sec["font"] if sec["font"] in ("inter", "narrow") else "narrow"
    sec["font_weight"] = int(_num(sec["font_weight"], 700))
    sec["font_size"] = min(400.0, max(8.0, _num(sec["font_size"], 100)))
    sec["color"] = _hex(sec["color"], "#F2EDE4")
    sec["align"] = sec["align"] if sec["align"] in ("left", "center", "right") else "center"
    sec["uppercase"] = sec["uppercase"] is not False
    sec["letter_spacing"] = _num(sec["letter_spacing"], 10)
    sec["line_gap"] = min(3.0, max(0.0, _num(sec["line_gap"], 0.3)))
    sec["padding"] = min(300.0, max(0.0, _num(sec["padding"], 36)))
    lines = raw.get("lines") if isinstance(raw.get("lines"), list) else []
    sec["lines"] = [{"color": _hex((ln or {}).get("color"), sec["color"]),
                     "size": min(400.0, max(8.0, _num((ln or {}).get("size"), sec["font_size"])))}
                    if isinstance(ln, dict) else {"color": sec["color"], "size": sec["font_size"]} for ln in lines]
    return sec


def merge_borders(layers: list) -> dict | None:
    """Every visible border layer drawn on a poster, as one: the frame from the topmost, each text box from
    the topmost one that has text there (so a top-slot and a bottom-slot overlay can share one frame)."""
    borders = [l for l in layers if isinstance(l, dict) and l.get("type") == "border" and l.get("visible", True)]
    if not borders:
        return None
    top = borders[-1]
    out = {"fill": _hex(top.get("fill"), "#0E0D0C"),
           "thickness": min(200.0, max(0.0, _num(top.get("thickness"), 30))),
           "radius": min(200.0, max(0.0, _num(top.get("radius"), 0)))}
    for side in ("top", "bottom"):
        have = [b for b in borders if isinstance(b.get(side), dict) and str(b[side].get("text") or "").strip()]
        out[side] = border_section((have or [top])[-1].get(side))
    return out


def border_layout(b: dict, vars: dict) -> dict:
    """Where everything goes, on the 1000x1500 canvas: the poster box and one text layer per line.
    Each band is as tall as its lines (cap height plus the gap between them) and its padding; with no text
    it's just the frame's thickness. Spare width goes to the sides, so the poster is never cropped.
    The editor mirrors this in app.js (borderLayout)."""
    t = b["thickness"]
    texts, heights = {}, {}
    for side in ("top", "bottom"):
        sec = b[side]
        filled = fill_template(sec["text"], vars).replace("\r", "")
        lines = filled.split("\n")
        if not filled.strip():
            texts[side], heights[side] = [], t
            continue
        while lines and not lines[-1].strip():  # trailing blank lines add nothing
            lines.pop()
        cap = CAP_HEIGHT.get(sec["font"], 0.72)
        rows = []
        for i, text in enumerate(lines):
            st = sec["lines"][i] if i < len(sec["lines"]) else {"color": sec["color"], "size": sec["font_size"]}
            rows.append((text.translate(_CONTROL), st["size"], st["color"]))
        body = sum(cap * size for _, size, _ in rows) + sum(sec["line_gap"] * size for _, size, _ in rows[1:])
        texts[side], heights[side] = rows, max(t, body + 2 * sec["padding"])
    scale = 1.0
    if heights["top"] + heights["bottom"] > CANVAS_H - MIN_POSTER_H:  # too much text: everything shrinks to fit
        scale = (CANVAS_H - MIN_POSTER_H) / (heights["top"] + heights["bottom"])
    top_h, bot_h = heights["top"] * scale, heights["bottom"] * scale
    win_w, win_h = CANVAS_W - 2 * t, CANVAS_H - top_h - bot_h
    pw = max(1.0, min(win_w, win_h * 2 / 3))
    ph = pw * 1.5
    px, py = (CANVAS_W - pw) / 2, top_h + (win_h - ph) / 2
    out = []
    for side, y0, y1 in (("top", 0.0, py), ("bottom", py + ph, float(CANVAS_H))):
        rows, sec = texts[side], b[side]
        if not rows:
            continue
        cap = CAP_HEIGHT.get(sec["font"], 0.72)
        body = sum(cap * s * scale for _, s, _ in rows) + sum(sec["line_gap"] * s * scale for _, s, _ in rows[1:])
        y = y0 + (y1 - y0 - body) / 2
        inset = max(t, 30.0)
        for i, (text, size, colour) in enumerate(rows):
            size *= scale
            if i:
                y += sec["line_gap"] * size
            if text.strip():
                out.append({"type": "text", "x": inset, "y": y, "w": CANVAS_W - 2 * inset, "h": cap * size, "text": text,
                            "font": sec["font"], "font_weight": sec["font_weight"], "font_size": size,
                            "letter_spacing": sec["letter_spacing"], "color": colour, "align": sec["align"],
                            "uppercase": sec["uppercase"], "fit": True, "padding": 0, "rotation": 0, "opacity": 1,
                            "visible": True, "prefilled": True})
            y += cap * size
    return {"poster": (px, py, pw, ph), "texts": out}


def border_base(original: Image.Image, base: Image.Image, b: dict, box: tuple) -> Image.Image:
    """The frame in its colour, with the whole poster scaled down from the original in one step inside it."""
    W, H = base.size
    sx, sy = W / CANVAS_W, H / CANVAS_H
    px, py, pw, ph = box
    x0, y0 = round(px * sx), round(py * sy)
    w, h = max(1, round(pw * sx)), max(1, round(ph * sy))
    out = Image.new("RGB", (W, H), b["fill"])
    poster = crop_2x3(original).resize((w, h), Image.LANCZOS)
    r = round(min(b["radius"], pw / 2, ph / 2) * sx)
    if r > 0:
        big = Image.new("L", (w * 4, h * 4), 0)
        from PIL import ImageDraw
        ImageDraw.Draw(big).rounded_rectangle((0, 0, w * 4 - 1, h * 4 - 1), radius=r * 4, fill=255)
        out.paste(poster, (x0, y0), big.resize((w, h), Image.LANCZOS))
    else:
        out.paste(poster, (x0, y0))
    return out


MARKER = b"placarrd-overlay/1"


def has_marker(data: bytes) -> bool:
    """True when a poster was made by Placarrd (so it must never be kept as an original)."""
    try:
        im = Image.open(io.BytesIO(data))
        comment, desc = im.info.get("comment") or b"", str(im.getexif().get(0x010E, ""))
        return any(m in comment or m.decode() in desc for m in (MARKER, b"placard-overlay/1"))  # ImageDescription survives some re-encoders
    except Exception:
        return False


def render_to_jpeg(poster_bytes: bytes, layers: list[dict], vars: dict, quality: int = 92) -> bytes:
    img = Image.open(io.BytesIO(poster_bytes))
    base = normalise_poster(img)
    border = merge_borders(layers)
    if border:  # the frame and poster go first, its text next, then every other layer on top
        lay = border_layout(border, vars or {})
        base = border_base(img, base, border, lay["poster"])
        layers = lay["texts"] + [l for l in layers if not (isinstance(l, dict) and l.get("type") == "border")]
    out = render_layers(base, layers, vars).convert("RGB")
    exif = Image.Exif()
    exif[0x010E] = MARKER.decode()
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=quality, optimize=False, comment=MARKER, exif=exif)
    return buf.getvalue()


# --------------------------------------------------------------------------
# TV readability
# --------------------------------------------------------------------------
# On a TV home screen a poster sits in a row of six or seven, about 240 px wide on a 1080p screen, and is
# seen from across the room. Text under ~50 units (on the 1000-wide canvas) is then under ~12 px: too small to
# read from the sofa. The designer's TV preview mirrors this in app.js (tvReadability).
TV_CARD_PX = 240
TV_MIN_FONT = 50


def readability(layers: list, vars: dict) -> list[dict]:
    """One entry per line of text the overlay draws, with its final size (after shrink-to-fit and the
    frame's own scaling) and whether it's big enough to read on a TV."""
    layers = [l for l in layers if isinstance(l, dict)]
    texts = []
    border = merge_borders(layers)
    if border:
        bid = [l for l in layers if l.get("type") == "border" and l.get("visible", True)][-1].get("id") or "border"
        texts += [{**t, "id": f"{bid}-{i}"} for i, t in enumerate(border_layout(border, vars)["texts"])]
    texts += [l for l in layers if l.get("type") == "text" and l.get("visible", True)]
    out = []
    for raw in texts:
        l = clean_layer(raw)
        if l["w"] <= 0 or l["h"] <= 0:
            continue
        text = (l.get("text", "") if l.get("prefilled") else fill_template(l.get("text", ""), vars)).translate(_CONTROL)
        if l.get("uppercase", True):
            text = text.upper()
        if not text.strip():
            continue
        size = fitted_size(l, text)
        out.append({"layer": str(l.get("id") or ""), "text": text.strip(), "font_size": round(size, 1),
                    "tv_px": round(size * TV_CARD_PX / CANVAS_W, 1), "readable": size >= TV_MIN_FONT})
    return out
