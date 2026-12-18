"""Generate two original stand-in posters used as the editor's built-in samples
(the real app previews on posters from your Silo library)."""
import math
import sys
from pathlib import Path

import cairocffi as cairo
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = Path(sys.argv[1])
OUT.mkdir(parents=True, exist_ok=True)
FONTS = Path(__file__).resolve().parent.parent / "fonts"
W, H = 1000, 1500


def to_pil(s):
    a = np.frombuffer(s.get_data(), np.uint8).reshape(H, W, 4)
    return Image.fromarray(a[..., [2, 1, 0]].copy())


def noise(img, amt=10, seed=1):
    rng = np.random.default_rng(seed)
    a = np.asarray(img).astype(np.int16)
    n = rng.normal(0, amt, a.shape[:2])[..., None]
    return Image.fromarray(np.clip(a + n, 0, 255).astype(np.uint8))


def title(img, text, sub, y, color=(236, 228, 214)):
    d = ImageDraw.Draw(img)
    size = 150
    while True:
        f = ImageFont.truetype(str(FONTS / "Inter-Black.otf"), size)
        tr = size * 0.17
        widths = [f.getlength(c) for c in text]
        tw = sum(widths) + tr * (len(text) - 1)
        if tw < 860:
            break
        size -= 4
    x = (W - tw) / 2
    for c, w in zip(text, widths):
        d.text((x, y), c, font=f, fill=color, anchor="ls")
        x += w + tr
    fs = ImageFont.truetype(str(FONTS / "Inter-SemiBold.otf"), 30)
    d.text((W / 2, y + 62), sub, font=fs, fill=(190, 180, 165), anchor="ms")


# --- 1: "The Long Descent" — looking down a concrete shaft -----------------
s = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
c = cairo.Context(s)
g = cairo.RadialGradient(500, 620, 20, 500, 620, 900)
g.add_color_stop_rgb(0, 0.95, 0.78, 0.45)
g.add_color_stop_rgb(0.12, 0.55, 0.38, 0.2)
g.add_color_stop_rgb(0.5, 0.12, 0.11, 0.1)
g.add_color_stop_rgb(1, 0.03, 0.03, 0.035)
c.set_source(g); c.paint()
for i in range(26):
    t = i / 25
    r = 40 + (t ** 1.7) * 900
    c.set_line_width(2 + t * 18)
    c.set_source_rgba(0.02, 0.02, 0.02, 0.35 + 0.4 * t)
    c.arc(500, 620 + t * 120, r, 0, 2 * math.pi); c.stroke()
    c.set_line_width(1 + t * 3)
    c.set_source_rgba(0.9, 0.7, 0.4, 0.25 * (1 - t))
    c.arc(500, 620 + t * 120, r + 6 + t * 10, math.pi * 1.1, math.pi * 1.9); c.stroke()
# spiral stair rail
c.set_source_rgba(0.85, 0.65, 0.35, 0.5); c.set_line_width(3)
for k in range(400):
    t = k / 400
    a = t * 9 * math.pi
    r = 60 + t ** 1.6 * 700
    x, y = 500 + r * math.cos(a), 620 + t * 120 + r * math.sin(a) * 0.98
    (c.move_to if k == 0 else c.line_to)(x, y)
c.stroke()
# figure
c.set_source_rgb(0.02, 0.02, 0.02)
c.arc(500, 1010, 14, 0, 2 * math.pi); c.fill()
c.move_to(486, 1024); c.line_to(514, 1024); c.line_to(522, 1100); c.line_to(478, 1100); c.close_path(); c.fill()
img = to_pil(s).filter(ImageFilter.GaussianBlur(0.6))
v = Image.new("L", (W, H), 0); dv = ImageDraw.Draw(v)
dv.rectangle((0, 1080, W, H), fill=255)
img = Image.composite(Image.new("RGB", (W, H), (8, 8, 9)), img, v.filter(ImageFilter.GaussianBlur(120)))
img = noise(img, 7)
title(img, "DESCENT", "AN ORIGINAL SERIES", 1290)
img.save(OUT / "sample-series.jpg", quality=93)

# --- 2: "Saltwater" — a lighthouse at dusk ------------------------------------
s = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
c = cairo.Context(s)
g = cairo.LinearGradient(0, 0, 0, H)
g.add_color_stop_rgb(0, 0.07, 0.12, 0.2)
g.add_color_stop_rgb(0.45, 0.62, 0.38, 0.3)
g.add_color_stop_rgb(0.62, 0.93, 0.62, 0.38)
g.add_color_stop_rgb(0.63, 0.12, 0.16, 0.2)
g.add_color_stop_rgb(1, 0.03, 0.05, 0.07)
c.set_source(g); c.paint()
c.set_source_rgba(1, 0.85, 0.6, 0.8); c.arc(330, 900, 70, 0, 2 * math.pi); c.fill()
for i in range(60):
    y = 950 + i * 9
    c.set_source_rgba(1, 0.75, 0.5, 0.25 * (1 - i / 60))
    c.rectangle(330 - 120 + (i % 5) * 9, y, 240 - (i % 7) * 12, 2); c.fill()
c.set_source_rgb(0.03, 0.04, 0.05)
c.move_to(560, 1060); c.line_to(1000, 980); c.line_to(1000, 1500); c.line_to(480, 1500); c.close_path(); c.fill()
c.move_to(730, 1010); c.line_to(790, 1010); c.line_to(778, 640); c.line_to(742, 640); c.close_path(); c.fill()
c.rectangle(732, 610, 56, 34); c.fill()
c.move_to(730, 610); c.line_to(760, 580); c.line_to(790, 610); c.close_path(); c.fill()
beam = cairo.LinearGradient(760, 625, 160, 470)
beam.add_color_stop_rgba(0, 1, 0.95, 0.75, 0.55); beam.add_color_stop_rgba(1, 1, 0.95, 0.75, 0)
c.set_source(beam); c.move_to(760, 625); c.line_to(0, 380); c.line_to(0, 560); c.close_path(); c.fill()
c.set_source_rgb(1, 0.95, 0.8); c.rectangle(744, 616, 32, 22); c.fill()
img = noise(to_pil(s).filter(ImageFilter.GaussianBlur(0.8)), 6, 2)
title(img, "SALTWATER", "A FILM", 1300)
img.save(OUT / "sample-movie.jpg", quality=93)
print("ok")
