"""Collection posters: a generated Placarrd poster with the collection's name, or one the user uploads.

Generated posters are 1000x1500 JPEGs. Each collection gets one of a few colour themes, picked
from its name, so a shelf of them doesn't look like one poster repeated. Uploaded posters live in
/data/posters/<collection id>.jpg and are sent to Silo as they are (resized to fit 1000x1500).
"""
from __future__ import annotations

import hashlib
import io
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, UnidentifiedImageError

from . import store
from .render import load_font

W, H = 1000, 1500
STYLE = 2  # bump when the generated design changes, so Silo gets the new one
INK, BONE, MUTED = (15, 14, 13), (242, 237, 228), (145, 139, 129)
AMBER = (227, 163, 60)
THEMES = [  # glow colour, shape colour
    ((227, 163, 60), (227, 163, 60)),   # amber
    ((62, 156, 148), (62, 156, 148)),   # teal
    ((122, 92, 194), (150, 120, 220)),  # plum
    ((201, 67, 44), (220, 92, 66)),     # red
    ((60, 110, 200), (92, 140, 225)),   # blue
]
MAX_UPLOAD = 10 * 1024 * 1024
MODES = ("auto", "custom", "silo")  # silo: leave the poster to Silo (its own collage)


def theme(name: str) -> int:
    return int(hashlib.sha1(name.strip().lower().encode()).hexdigest(), 16) % len(THEMES)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, width: int) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) <= width or not line:
            line = trial
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def _fit(draw, text: str, width: int, height: int, max_lines: int = 4):
    """The biggest Inter Black size (and its lines) that fits the box in max_lines lines."""
    for size in range(200, 59, -6):
        font = load_font("inter", 900, size)
        lines = _wrap(draw, text, font, width)
        if len(lines) <= max_lines and len(lines) * size * 1.02 <= height and all(draw.textlength(l, font=font) <= width for l in lines):
            return font, size, lines
    font = load_font("inter", 900, 60)
    lines = _wrap(draw, text, font, width)
    return font, 60, lines[:max_lines - 1] + [" ".join(lines[max_lines - 1:])[:40] + "…"] if len(lines) > max_lines else lines


def generate(name: str, kind_label: str = "Collection") -> bytes:
    """A Placarrd-branded poster with the collection's name, as JPEG bytes."""
    name = re.sub(r"\s+", " ", str(name or "Collection")).strip() or "Collection"
    glow, shape = THEMES[theme(name)]
    img = Image.new("RGB", (W, H), INK)

    # a soft glow in the theme colour from the top right, drawn small and scaled up
    g = Image.new("RGB", (W // 4, H // 4), INK)
    gd = ImageDraw.Draw(g)
    gd.ellipse((W // 4 - 190, -120, W // 4 + 90, 150), fill=tuple(int(c * .55 + 15 * .45) for c in glow))
    g = g.filter(ImageFilter.GaussianBlur(38)).resize((W, H), Image.BILINEAR)
    img = Image.blend(img, g, 1.0)

    # a fanned stack of poster shapes: what a collection is
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    for dx, dy, rot, alpha in ((175, 150, -11, 40), (485, 150, 11, 40), (350, 105, 0, 95)):
        card = Image.new("RGBA", (300, 450), (0, 0, 0, 0))
        cd = ImageDraw.Draw(card)
        cd.rounded_rectangle((0, 0, 299, 449), radius=22, fill=shape + (alpha,), outline=shape + (min(255, alpha + 90),), width=4)
        card = card.rotate(rot, resample=Image.BICUBIC, expand=True)
        layer.alpha_composite(card, (dx - (card.width - 300) // 2, dy - (card.height - 450) // 2))
    img = Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")

    # fade the lower part to ink so the name reads on any theme
    fade = Image.linear_gradient("L").resize((W, H))
    img = Image.composite(Image.new("RGB", (W, H), INK), img, fade.point(lambda v: max(0, min(255, int((v - 70) * 1.6)))))

    d = ImageDraw.Draw(img)
    pad = 78
    font, size, lines = _fit(d, name, W - pad * 2, 640)
    line_h = int(size * 1.02)
    brand_y = H - 120
    top = brand_y - 70 - line_h * len(lines)
    # the kicker above the name
    kicker = load_font("narrow", 700, 44)
    label = " ".join(kind_label.upper())
    d.text((pad, top - 78), label, font=kicker, fill=glow)
    for i, line in enumerate(lines):
        d.text((pad, top + i * line_h), line, font=font, fill=BONE)
    # Placarrd mark + wordmark, bottom left (the header's logo)
    mark_h = 40
    d.rectangle((pad, brand_y, pad + 28, brand_y + mark_h), fill=AMBER)
    d.rectangle((pad, brand_y + mark_h - 14, pad + 28, brand_y + mark_h - 7), fill=INK)
    word = load_font("narrow", 700, 40)
    x = pad + 48
    for ch in "PLACARRD":
        d.text((x, brand_y - 2), ch, font=word, fill=BONE)
        x += d.textlength(ch, font=word) + 8
    out = io.BytesIO()
    img.save(out, "JPEG", quality=90)
    return out.getvalue()


# ---------------------------------------------------------------- uploaded posters
def _dir() -> Path:
    p = Path(store.DATA) / "posters"
    p.mkdir(parents=True, exist_ok=True)
    return p


def custom_path(cid: str) -> Path:
    return _dir() / f"{re.sub(r'[^A-Za-z0-9_-]', '_', cid)}.jpg"


def save_custom(cid: str, data: bytes) -> str:
    """Store an uploaded poster (any common image format) as a 1000x1500 JPEG. Returns its hash."""
    if len(data) > MAX_UPLOAD:
        raise ValueError("That image is over 10 MB")
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except (UnidentifiedImageError, OSError):
        raise ValueError("That isn't an image Placarrd can read (use JPEG, PNG or WebP)")
    im = im.convert("RGB")
    # fill 2:3, cropping the overflow from the middle
    scale = max(W / im.width, H / im.height)
    im = im.resize((max(W, round(im.width * scale)), max(H, round(im.height * scale))), Image.LANCZOS)
    left, top = (im.width - W) // 2, (im.height - H) // 2
    im = im.crop((left, top, left + W, top + H))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=92)
    custom_path(cid).write_bytes(out.getvalue())
    return hashlib.sha1(out.getvalue()).hexdigest()[:12]


def custom(cid: str) -> bytes | None:
    p = custom_path(cid)
    return p.read_bytes() if p.exists() else None


def remove_custom(cid: str) -> None:
    p = custom_path(cid)
    if p.exists():
        p.unlink()


def for_collection(col: dict, title: str, key: str) -> tuple[bytes, str] | None:
    """The poster this collection should have on Silo and a signature of it; None leaves it to Silo.
    key is the Silo collection's key (per-person collections share their parent's upload)."""
    mode = col.get("poster") if col.get("poster") in MODES else "auto"
    if mode == "silo":
        return None
    if mode == "custom":
        data = custom(col["id"])
        if data:
            return data, "c:" + hashlib.sha1(data).hexdigest()[:12]
    sig = f"a{STYLE}:" + hashlib.sha1(title.encode()).hexdigest()[:12]
    return generate(title), sig
