"""Draws the seasonal pack's decorations (app/assets/seasonal/*.png).

Each one is a transparent 1000x1500 frame (saved at 1.5x) that hugs the poster's edges and leaves the middle clear.
Everything is drawn from code with a fixed seed, so the art is reproducible and carries no third-party licence:

    python scripts/make_seasonal_art.py
"""
from __future__ import annotations

import math
import random
import sys
from pathlib import Path

import cairocffi as cairo

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "app" / "assets" / "seasonal"
W, H, SCALE = 1000, 1500, 1.5
TAU = math.tau


def rgb(hexstr: str, a: float = 1.0):
    h = hexstr.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)) + (a,)


def mix(c1, c2, t):
    return tuple(a + (b - a) * t for a, b in zip(c1, c2))


def canvas():
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, int(W * SCALE), int(H * SCALE))
    ctx = cairo.Context(surf)
    ctx.scale(SCALE, SCALE)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    return surf, ctx


def save(surf, name: str):
    OUT.mkdir(parents=True, exist_ok=True)
    surf.write_to_png(str(OUT / f"{name}.png"))
    # re-save through Pillow so the files stay small
    from PIL import Image
    im = Image.open(OUT / f"{name}.png")
    im.save(OUT / f"{name}.png", optimize=True)


# ------------------------------------------------------------------ shared pieces
def edge_glow(ctx, color, width=140, alpha=0.55):
    """A soft colour wash along every edge, fading to clear inside."""
    for x0, y0, x1, y1, rect in (
        (0, 0, 0, width, (0, 0, W, width)), (0, H, 0, H - width, (0, H - width, W, width)),
        (0, 0, width, 0, (0, 0, width, H)), (W, 0, W - width, 0, (W - width, 0, width, H)),
    ):
        g = cairo.LinearGradient(x0, y0, x1, y1)
        g.add_color_stop_rgba(0, *color[:3], alpha)
        g.add_color_stop_rgba(1, *color[:3], 0)
        ctx.rectangle(*rect)
        ctx.set_source(g)
        ctx.fill()


def frame_path(inset):
    """Points round the poster, inset from the edge, one unit apart, clockwise from the top left."""
    pts = []
    x0, y0, x1, y1 = inset, inset, W - inset, H - inset
    for (ax, ay), (bx, by) in (((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))):
        n = int(math.hypot(bx - ax, by - ay))
        for i in range(n):
            pts.append((ax + (bx - ax) * i / n, ay + (by - ay) * i / n))
    return pts


def swag_path(y, drop, count, x0=0, x1=W, step=1.0):
    """Points along a garland draped in `count` swags across the top."""
    pts = []
    span = (x1 - x0) / count
    x = x0
    while x <= x1:
        t = ((x - x0) % span) / span
        pts.append((x, y + drop * math.sin(math.pi * t)))
        x += step
    return pts


def sparkle(ctx, x, y, r, color=(1, 1, 1, 1)):
    """A four-point star with a soft glow."""
    g = cairo.RadialGradient(x, y, 0, x, y, r * 1.6)
    g.add_color_stop_rgba(0, *color[:3], 0.55 * color[3])
    g.add_color_stop_rgba(1, *color[:3], 0)
    ctx.arc(x, y, r * 1.6, 0, TAU)
    ctx.set_source(g)
    ctx.fill()
    ctx.move_to(x, y - r)
    for a in range(1, 9):
        ang = -math.pi / 2 + a * math.pi / 4
        rr = r if a % 2 == 0 else r * 0.22
        ctx.line_to(x + rr * math.cos(ang), y + rr * math.sin(ang))
    ctx.close_path()
    ctx.set_source_rgba(*color)
    ctx.fill()


def tinsel(ctx, pts, colors, rnd, length=(14, 30), density=5, width=1.6):
    """Tinsel: a rope of short shiny strands sticking out every way from a path."""
    for i, (x, y) in enumerate(pts):
        for _ in range(density):
            base = rnd.choice(colors)
            shade = rnd.random()
            c = mix(base, (1, 1, 1, 1), 0.55) if shade > 0.86 else mix(base, (0, 0, 0, 1), 0.35 * rnd.random()) if shade < 0.4 else base
            ang = rnd.random() * TAU
            L = rnd.uniform(*length)
            dx, dy = math.cos(ang) * L, math.sin(ang) * L
            ctx.move_to(x + dx * 0.15, y + dy * 0.15)
            ctx.curve_to(x + dx * 0.5 + rnd.uniform(-3, 3), y + dy * 0.5 + rnd.uniform(-3, 3),
                         x + dx * 0.8, y + dy * 0.8, x + dx, y + dy)
            ctx.set_source_rgba(*c[:3], 0.92)
            ctx.set_line_width(width * rnd.uniform(0.7, 1.2))
            ctx.stroke()
    for (x, y) in rnd.sample(pts, len(pts) // 30):  # glints
        sparkle(ctx, x + rnd.uniform(-20, 20), y + rnd.uniform(-20, 20), rnd.uniform(6, 12))


def bauble(ctx, x, y, r, color, string_from=None, pattern=None):
    if string_from:
        ctx.move_to(*string_from)
        ctx.line_to(x, y - r)
        ctx.set_source_rgba(0.85, 0.75, 0.45, 0.9)
        ctx.set_line_width(1.5)
        ctx.stroke()
    # cap
    ctx.rectangle(x - r * 0.28, y - r - r * 0.22, r * 0.56, r * 0.3)
    g = cairo.LinearGradient(x - r * 0.3, 0, x + r * 0.3, 0)
    for s, c in ((0, "#8a6a1f"), (0.5, "#f6e19a"), (1, "#8a6a1f")):
        g.add_color_stop_rgba(s, *rgb(c))
    ctx.set_source(g)
    ctx.fill()
    # ball
    g = cairo.RadialGradient(x - r * 0.35, y - r * 0.35, r * 0.05, x, y, r)
    g.add_color_stop_rgba(0, *mix(color, (1, 1, 1, 1), 0.7))
    g.add_color_stop_rgba(0.35, *color)
    g.add_color_stop_rgba(1, *mix(color, (0, 0, 0, 1), 0.55))
    ctx.arc(x, y, r, 0, TAU)
    ctx.set_source(g)
    ctx.fill()
    if pattern == "band":
        ctx.save()
        ctx.arc(x, y, r, 0, TAU)
        ctx.clip()
        ctx.rectangle(x - r, y - r * 0.16, 2 * r, r * 0.32)
        ctx.set_source_rgba(*rgb("#f3d27a", 0.9))
        ctx.fill()
        ctx.restore()
    ctx.arc(x - r * 0.38, y - r * 0.42, r * 0.18, 0, TAU)
    ctx.set_source_rgba(1, 1, 1, 0.75)
    ctx.fill()


def snowflake(ctx, x, y, r, rot, alpha=0.95, width=None):
    ctx.save()
    ctx.translate(x, y)
    ctx.rotate(rot)
    ctx.set_source_rgba(1, 1, 1, alpha)
    ctx.set_line_width(width or max(1.2, r / 7))
    for k in range(6):
        ctx.save()
        ctx.rotate(k * TAU / 6)
        ctx.move_to(0, 0)
        ctx.line_to(0, -r)
        for f in (0.45, 0.72):
            ctx.move_to(0, -r * f)
            ctx.line_to(r * 0.22, -r * f - r * 0.2)
            ctx.move_to(0, -r * f)
            ctx.line_to(-r * 0.22, -r * f - r * 0.2)
        ctx.stroke()
        ctx.restore()
    ctx.restore()


def heart_path(ctx, x, y, s, rot=0.0):
    ctx.save()
    ctx.translate(x, y)
    ctx.rotate(rot)
    ctx.scale(s / 32, s / 32)
    ctx.move_to(0, 10)
    ctx.curve_to(-6, 4, -16, -2, -16, -9)
    ctx.curve_to(-16, -16, -8, -19, 0, -11)
    ctx.curve_to(8, -19, 16, -16, 16, -9)
    ctx.curve_to(16, -2, 6, 4, 0, 10)
    ctx.close_path()
    ctx.restore()


def bunting(ctx, pts_y, colors, rnd, x0=0, x1=W, flag_w=58, flag_h=74, drop=60, swags=3, y=0):
    """String of triangular flags draped across the top."""
    span = (x1 - x0) / swags
    line = lambda x: y + drop * math.sin(math.pi * (((x - x0) % span) / span))
    ctx.set_source_rgba(0.95, 0.92, 0.85, 0.95)
    ctx.set_line_width(3)
    ctx.move_to(x0, line(x0))
    for xi in range(int(x0), int(x1) + 1, 2):
        ctx.line_to(xi, line(xi))
    ctx.stroke()
    x, i = x0 + 8, 0
    while x + flag_w <= x1 + 20:
        xa, xb = x, x + flag_w
        ya, yb = line(xa), line(xb)
        tip = ((xa + xb) / 2, (ya + yb) / 2 + flag_h)
        c = colors[i % len(colors)]
        ctx.move_to(xa, ya)
        ctx.line_to(xb, yb)
        ctx.line_to(*tip)
        ctx.close_path()
        g = cairo.LinearGradient(0, min(ya, yb), 0, tip[1])
        g.add_color_stop_rgba(0, *mix(c, (1, 1, 1, 1), 0.15))
        g.add_color_stop_rgba(1, *mix(c, (0, 0, 0, 1), 0.22))
        ctx.set_source(g)
        ctx.fill_preserve()
        ctx.set_source_rgba(0, 0, 0, 0.18)
        ctx.set_line_width(1)
        ctx.stroke()
        if i % 3 == 1:  # polka dots on some flags
            for _ in range(3):
                u, v = rnd.uniform(0.2, 0.8), rnd.uniform(0.1, 0.5)
                px = xa + (xb - xa) * u
                py = (ya + yb) / 2 + flag_h * v * (1 - abs(u - 0.5))
                ctx.arc(px, py, 4, 0, TAU)
                ctx.set_source_rgba(1, 1, 1, 0.8)
                ctx.fill()
        x += flag_w + 10
        i += 1


def drift(ctx, y_base, rnd, height=70, color="#ffffff"):
    """A snow drift along the bottom edge."""
    ctx.move_to(0, H)
    ctx.line_to(0, y_base - height * 0.6)
    x = 0
    while x < W:
        nx = x + rnd.uniform(80, 170)
        ctx.curve_to(x + (nx - x) * 0.3, y_base - height * rnd.uniform(0.7, 1.1),
                     x + (nx - x) * 0.7, y_base - height * rnd.uniform(0.7, 1.1), nx, y_base - height * rnd.uniform(0.35, 0.75))
        x = nx
    ctx.line_to(W, H)
    ctx.close_path()
    g = cairo.LinearGradient(0, y_base - height, 0, H)
    g.add_color_stop_rgba(0, *rgb(color))
    g.add_color_stop_rgba(0.6, *rgb("#e4eefa"))
    g.add_color_stop_rgba(1, *rgb("#c9dbef"))
    ctx.set_source(g)
    ctx.fill()


# ------------------------------------------------------------------ the frames
def christmas():
    rnd = random.Random(25)
    surf, ctx = canvas()
    edge_glow(ctx, rgb("#0b3d1f"), 170, 0.75)
    red, gold, green = rgb("#d4202c"), rgb("#f2c14e"), rgb("#1f7a3a")
    # a thick rope of tinsel round the edge, then a draped swag across the top
    tinsel(ctx, frame_path(34), [red, red, gold], rnd, length=(24, 46), density=6, width=3.2)
    swag = swag_path(60, 110, 3, step=1.0)
    tinsel(ctx, swag, [gold, gold, red], rnd, length=(20, 40), density=6, width=3)
    # baubles hang where the swags meet and at their lowest points
    span = W / 3
    for k, (bx, col, r) in enumerate([(span * 0.5, red, 52), (span * 1.5, green, 58), (span * 2.5, red, 52),
                                      (span, gold, 40), (span * 2, gold, 40)]):
        by = 60 + 110 * math.sin(math.pi * ((bx % span) / span))
        bauble(ctx, bx, by + 30 + r, r, col, string_from=(bx, by), pattern="band" if k % 2 else None)
    for x, y, col, r in ((34, 330, gold, 34), (W - 34, 330, green, 34), (34, 760, red, 30), (W - 34, 760, gold, 30)):
        bauble(ctx, x, y, r, col, pattern="band")
    # holly in the bottom corners
    for cx, flip in ((95, 1), (W - 95, -1)):
        holly(ctx, cx, H - 95, flip)
    # a few glints over the top
    for _ in range(30):
        x, y = rnd.uniform(10, W - 10), rnd.choice([rnd.uniform(5, 200), rnd.uniform(H - 160, H - 5)])
        sparkle(ctx, x, y, rnd.uniform(6, 13), rgb("#fff6d8"))
    save(surf, "christmas-tinsel")


def holly(ctx, x, y, flip):
    leaf = rgb("#1d6b34")
    for ang in (-0.9, -0.2, 0.55):
        ctx.save()
        ctx.translate(x, y)
        ctx.scale(1.7, 1.7)
        ctx.rotate(ang * flip - math.pi / 2)
        # spiky leaf: points on the outline, with a scoop between each pair
        top = [(t * 95, -22 * math.sin(math.pi * t)) for t in (i / 5 for i in range(6))]
        bot = [(x, -y) for x, y in reversed(top)]
        ctx.move_to(*top[0])
        for ring in (top, bot):
            for (ax, ay), (bx, by) in zip(ring, ring[1:]):
                mx, my = (ax + bx) / 2, (ay + by) / 2 * 0.55
                ctx.curve_to(mx, my, mx, my, bx, by)
            if ring is top:
                ctx.line_to(*bot[0])
        ctx.close_path()
        g = cairo.LinearGradient(0, -25, 0, 25)
        g.add_color_stop_rgba(0, *mix(leaf, (1, 1, 1, 1), 0.2))
        g.add_color_stop_rgba(1, *mix(leaf, (0, 0, 0, 1), 0.35))
        ctx.set_source(g)
        ctx.fill()
        ctx.move_to(4, 0)
        ctx.line_to(90, 0)
        ctx.set_source_rgba(0.6, 0.85, 0.55, 0.6)
        ctx.set_line_width(2)
        ctx.stroke()
        ctx.restore()
    for dx, dy in ((-14, -10), (17, -4), (0, 17)):
        bauble_berry(ctx, x + dx * flip, y + dy, 18)


def bauble_berry(ctx, x, y, r):
    g = cairo.RadialGradient(x - r * 0.4, y - r * 0.4, 1, x, y, r)
    g.add_color_stop_rgba(0, 1, 0.75, 0.7, 1)
    g.add_color_stop_rgba(0.4, *rgb("#d01f2a"))
    g.add_color_stop_rgba(1, *rgb("#7a0d14"))
    ctx.arc(x, y, r, 0, TAU)
    ctx.set_source(g)
    ctx.fill()


def winter():
    rnd = random.Random(12)
    surf, ctx = canvas()
    edge_glow(ctx, rgb("#9cc7ff"), 190, 0.6)
    # snow along the top with icicles
    ctx.move_to(0, 0)
    ctx.line_to(W, 0)
    ctx.line_to(W, 30)
    x = W
    while x > 0:
        nx = max(0, x - rnd.uniform(60, 130))
        ctx.curve_to(x - (x - nx) * 0.3, 30 + rnd.uniform(10, 22), x - (x - nx) * 0.7, 30 + rnd.uniform(10, 22), nx, 30 + rnd.uniform(0, 8))
        x = nx
    ctx.close_path()
    g = cairo.LinearGradient(0, 0, 0, 55)
    g.add_color_stop_rgba(0, *rgb("#ffffff"))
    g.add_color_stop_rgba(1, *rgb("#dbe8f7"))
    ctx.set_source(g)
    ctx.fill()
    x = 14
    while x < W - 10:
        L = rnd.choice([rnd.uniform(40, 90), rnd.uniform(90, 170)]) if rnd.random() > 0.25 else rnd.uniform(20, 40)
        w = rnd.uniform(12, 22)
        ctx.move_to(x - w / 2, 36)
        ctx.curve_to(x - w / 3, 36 + L * 0.5, x - 1, 36 + L * 0.9, x, 36 + L)
        ctx.curve_to(x + 1, 36 + L * 0.9, x + w / 3, 36 + L * 0.5, x + w / 2, 36)
        ctx.close_path()
        g = cairo.LinearGradient(x - w / 2, 0, x + w / 2, 0)
        g.add_color_stop_rgba(0, 0.75, 0.88, 1, 0.85)
        g.add_color_stop_rgba(0.45, 1, 1, 1, 0.95)
        g.add_color_stop_rgba(1, 0.6, 0.78, 0.95, 0.85)
        ctx.set_source(g)
        ctx.fill()
        x += rnd.uniform(20, 40)
    drift(ctx, H - 40, rnd, height=110)
    # snowflakes down the sides and across the top, bigger near the edges
    for _ in range(85):
        side = rnd.random()
        if side < 0.35:
            x, y = rnd.uniform(0, 110), rnd.uniform(80, H - 100)
        elif side < 0.7:
            x, y = rnd.uniform(W - 110, W), rnd.uniform(80, H - 100)
        else:
            x, y = rnd.uniform(0, W), rnd.uniform(60, 220)
        edge = min(x, W - x, y)
        r = rnd.uniform(10, 18) if edge > 90 else rnd.uniform(18, 42)
        if rnd.random() < 0.45:
            ctx.arc(x, y, r * 0.35, 0, TAU)
            ctx.set_source_rgba(1, 1, 1, rnd.uniform(0.6, 0.95))
            ctx.fill()
        else:
            snowflake(ctx, x, y, r, rnd.random(), alpha=rnd.uniform(0.75, 1))
    save(surf, "winter-snow")


def new_year():
    rnd = random.Random(2027)
    surf, ctx = canvas()
    edge_glow(ctx, rgb("#120a24"), 190, 0.75)
    gold, silver = rgb("#f2c14e"), rgb("#e8e8f0")
    palette = [gold, gold, silver, rgb("#ff4f8b"), rgb("#4fc3ff"), rgb("#b388ff")]
    # streamers curling down from the top
    for k in range(9):
        x = 40 + k * (W - 80) / 8 + rnd.uniform(-20, 20)
        c = rnd.choice(palette)
        ctx.move_to(x, -5)
        y, amp = 0, rnd.uniform(18, 30)
        L = rnd.uniform(200, 340)
        for i in range(1, 60):
            t = i / 59
            ctx.line_to(x + amp * math.sin(t * 5 * math.pi + k), t * L)
        ctx.set_source_rgba(*c[:3], 0.95)
        ctx.set_line_width(11)
        ctx.stroke()
    # confetti: heavy at the top, thinning down the sides
    for _ in range(420):
        if rnd.random() < 0.55:
            x, y = rnd.uniform(0, W), abs(rnd.gauss(0, 150))
        else:
            x = rnd.choice([abs(rnd.gauss(0, 70)), W - abs(rnd.gauss(0, 70))])
            y = rnd.uniform(0, H)
        if y > H - 5:
            continue
        c = rnd.choice(palette)
        ctx.save()
        ctx.translate(x, y)
        ctx.rotate(rnd.random() * TAU)
        kind = rnd.random()
        if kind < 0.55:
            ctx.rectangle(-10, -5, 20, 10)
        elif kind < 0.8:
            ctx.arc(0, 0, 7, 0, TAU)
        else:
            ctx.move_to(-14, 0)
            ctx.curve_to(-6, -12, 6, 12, 14, 0)
            ctx.set_line_width(5)
            ctx.set_source_rgba(*c[:3], 0.95)
            ctx.stroke()
            ctx.restore()
            continue
        shade = rnd.uniform(0.75, 1)
        ctx.set_source_rgba(c[0] * shade, c[1] * shade, c[2] * shade, 0.95)
        ctx.fill()
        ctx.restore()
    # gold sparkle line round the edge
    for (x, y) in frame_path(24)[::48]:
        sparkle(ctx, x + rnd.uniform(-6, 6), y + rnd.uniform(-6, 6), rnd.uniform(9, 17), gold)
    for _ in range(26):
        sparkle(ctx, rnd.uniform(20, W - 20), rnd.uniform(10, 260), rnd.uniform(10, 22), rgb("#fff4cf"))
    save(surf, "new-year-confetti")


def valentine():
    rnd = random.Random(214)
    surf, ctx = canvas()
    edge_glow(ctx, rgb("#ff3d77"), 190, 0.55)
    pinks = [rgb("#ff3d77"), rgb("#e0144c"), rgb("#ff8fab"), rgb("#ffc2d1"), rgb("#b5103b")]
    pts = frame_path(48)
    rnd.shuffle(pts)
    placed = []
    for (x, y) in pts:
        if len(placed) > 120:
            break
        s = rnd.uniform(55, 115)
        if any(math.hypot(x - px, y - py) < (s + ps) * 0.42 for px, py, ps in placed):
            continue
        placed.append((x + rnd.uniform(-12, 12), y + rnd.uniform(-12, 12), s))
    for (x, y, s) in sorted(placed, key=lambda p: p[2]):
        c = rnd.choice(pinks)
        rot = rnd.uniform(-0.45, 0.45)
        heart_path(ctx, x, y, s, rot)
        if rnd.random() < 0.2:
            ctx.set_source_rgba(*c[:3], 0.95)
            ctx.set_line_width(6)
            ctx.stroke()
            continue
        g = cairo.RadialGradient(x - s * 0.2, y - s * 0.25, 1, x, y, s * 0.7)
        g.add_color_stop_rgba(0, *mix(c, (1, 1, 1, 1), 0.45))
        g.add_color_stop_rgba(0.5, *c)
        g.add_color_stop_rgba(1, *mix(c, (0, 0, 0, 1), 0.3))
        ctx.set_source(g)
        ctx.fill()
    for _ in range(40):
        x, y = rnd.choice([(rnd.uniform(0, W), rnd.uniform(0, 120)), (rnd.uniform(0, 120), rnd.uniform(0, H)),
                           (rnd.uniform(W - 120, W), rnd.uniform(0, H)), (rnd.uniform(0, W), rnd.uniform(H - 120, H))])
        sparkle(ctx, x, y, rnd.uniform(7, 14))
    save(surf, "valentine-hearts")


def egg(ctx, x, y, s, rot, base, deco, rnd):
    ctx.save()
    ctx.translate(x, y)
    ctx.rotate(rot)
    ctx.save()
    ctx.scale(s * 0.78, s)
    ctx.move_to(0, -1)
    ctx.curve_to(0.62, -1, 1, 0.1, 1, 0.38)
    ctx.curve_to(1, 0.85, 0.55, 1.05, 0, 1.05)
    ctx.curve_to(-0.55, 1.05, -1, 0.85, -1, 0.38)
    ctx.curve_to(-1, 0.1, -0.62, -1, 0, -1)
    ctx.close_path()
    ctx.restore()
    path = ctx.copy_path()
    g = cairo.RadialGradient(-s * 0.3, -s * 0.4, 1, 0, 0, s * 1.2)
    g.add_color_stop_rgba(0, *mix(base, (1, 1, 1, 1), 0.5))
    g.add_color_stop_rgba(0.6, *base)
    g.add_color_stop_rgba(1, *mix(base, (0, 0, 0, 1), 0.25))
    ctx.set_source(g)
    ctx.fill()
    ctx.append_path(path)
    ctx.clip()
    ctx.set_source_rgba(*deco)
    ctx.set_line_width(s * 0.09)
    style = rnd.randint(0, 2)
    if style == 0:  # zigzag band
        ctx.move_to(-s, 0)
        for i in range(9):
            ctx.line_to(-s + i * s / 4, -s * 0.12 if i % 2 else s * 0.12)
        ctx.stroke()
        ctx.move_to(-s, s * 0.45)
        ctx.line_to(s, s * 0.45)
        ctx.stroke()
    elif style == 1:  # dots
        for i in range(-2, 3):
            for j in range(-2, 3):
                ctx.arc(i * s * 0.36 + (j % 2) * s * 0.18, j * s * 0.4, s * 0.07, 0, TAU)
                ctx.fill()
    else:  # stripes
        for yy in (-0.45, 0.05, 0.5):
            ctx.move_to(-s, yy * s)
            ctx.curve_to(-s / 2, yy * s - s * 0.1, s / 2, yy * s + s * 0.1, s, yy * s)
            ctx.stroke()
    ctx.restore()


def grass(ctx, rnd, y_base, height=70):
    greens = [rgb("#4caf50"), rgb("#66bb6a"), rgb("#2e7d32"), rgb("#8bc34a")]
    ctx.rectangle(0, y_base, W, H - y_base)
    ctx.set_source_rgba(*rgb("#2e7d32"))
    ctx.fill()
    for x in range(-5, W + 5, 4):
        h = height * rnd.uniform(0.5, 1.1)
        lean = rnd.uniform(-18, 18)
        ctx.move_to(x - 5, y_base + 6)
        ctx.curve_to(x - 3, y_base - h * 0.5, x + lean * 0.5, y_base - h * 0.8, x + lean, y_base - h)
        ctx.curve_to(x + lean * 0.4, y_base - h * 0.7, x + 3, y_base - h * 0.4, x + 5, y_base + 6)
        ctx.close_path()
        ctx.set_source_rgba(*rnd.choice(greens))
        ctx.fill()


def flower(ctx, x, y, r, petal, centre="#ffd54f"):
    for k in range(5):
        a = k * TAU / 5
        ctx.arc(x + math.cos(a) * r * 0.6, y + math.sin(a) * r * 0.6, r * 0.48, 0, TAU)
        ctx.set_source_rgba(*petal)
        ctx.fill()
    ctx.arc(x, y, r * 0.35, 0, TAU)
    ctx.set_source_rgba(*rgb(centre))
    ctx.fill()


def easter():
    rnd = random.Random(4)
    surf, ctx = canvas()
    edge_glow(ctx, rgb("#fff3c4"), 180, 0.55)
    pastels = [rgb("#ffb3c6"), rgb("#bde0fe"), rgb("#caffbf"), rgb("#fdffb6"), rgb("#d0bfff"), rgb("#ffd6a5")]
    flags = [rgb("#ff8fab"), rgb("#7cc6fe"), rgb("#8fe388"), rgb("#ffe066"), rgb("#b69cff"), rgb("#ffb870")]
    bunting(ctx, None, flags, rnd, drop=80, swags=3, y=8, flag_w=96, flag_h=124)
    grass(ctx, rnd, H - 50, 140)
    # eggs nestled in the grass at both corners and a few along the bottom
    for x, y, s, rot in ((100, H - 110, 78, -0.25), (225, H - 80, 62, 0.2), (40, H - 60, 50, 0.1),
                         (W - 100, H - 110, 78, 0.25), (W - 228, H - 78, 60, -0.2), (W - 40, H - 60, 50, -0.1),
                         (W / 2 - 90, H - 60, 48, 0.15), (W / 2 + 60, H - 66, 54, -0.15)):
        base = rnd.choice(pastels)
        deco = mix(rnd.choice([rgb("#ffffff"), rgb("#7a5cc2"), rgb("#ff6f91")]), (1, 1, 1, 1), 0.1)
        egg(ctx, x, y, s, rot, base, deco, rnd)
    for _ in range(18):
        x = rnd.choice([rnd.uniform(10, 260), rnd.uniform(W - 260, W - 10), rnd.uniform(0, W)])
        flower(ctx, x, H - rnd.uniform(70, 150), rnd.uniform(14, 22), rnd.choice([rgb("#ffffff"), rgb("#ffb3c6"), rgb("#d0bfff")]))
    # little flowers climbing the sides
    for side in (0, 1):
        for y in range(300, H - 220, 90):
            x = rnd.uniform(22, 44) if side == 0 else W - rnd.uniform(22, 44)
            flower(ctx, x, y + rnd.uniform(-20, 20), rnd.uniform(14, 20), rnd.choice(pastels))
    save(surf, "easter-bunting")


def summer():
    rnd = random.Random(721)
    surf, ctx = canvas()
    # sun in the top-left corner
    g = cairo.RadialGradient(0, 0, 10, 0, 0, 420)
    g.add_color_stop_rgba(0, 1, 0.92, 0.45, 0.85)
    g.add_color_stop_rgba(0.4, 1, 0.78, 0.25, 0.35)
    g.add_color_stop_rgba(1, 1, 0.7, 0.2, 0)
    ctx.arc(0, 0, 340, 0, TAU)
    ctx.set_source(g)
    ctx.fill()
    for k in range(9):
        a = k * (math.pi / 2) / 8
        ctx.move_to(math.cos(a - 0.05) * 120, math.sin(a - 0.05) * 120)
        ctx.line_to(math.cos(a) * 230, math.sin(a) * 230)
        ctx.line_to(math.cos(a + 0.05) * 120, math.sin(a + 0.05) * 120)
        ctx.close_path()
        ctx.set_source_rgba(1, 0.85, 0.3, 0.85)
        ctx.fill()
    g = cairo.RadialGradient(-10, -10, 10, 0, 0, 110)
    g.add_color_stop_rgba(0, *rgb("#fff59d"))
    g.add_color_stop_rgba(1, *rgb("#ffb300"))
    ctx.arc(0, 0, 105, 0, TAU)
    ctx.set_source(g)
    ctx.fill()
    brights = [rgb("#ff595e"), rgb("#ffca3a"), rgb("#8ac926"), rgb("#1982c4"), rgb("#6a4c93"), rgb("#ff924c")]
    bunting(ctx, None, brights, rnd, x0=180, drop=75, swags=2, y=10, flag_w=92, flag_h=120)
    # waves along the bottom
    for k, (col, base, amp) in enumerate(((rgb("#4fc3f7"), H - 150, 22), (rgb("#0288d1"), H - 100, 18), (rgb("#01579b"), H - 50, 14))):
        ctx.move_to(0, H)
        ctx.line_to(0, base)
        for x in range(0, W + 6, 6):
            ctx.line_to(x, base + amp * math.sin(x / 55 + k * 1.7))
        ctx.line_to(W, H)
        ctx.close_path()
        ctx.set_source_rgba(*col[:3], 0.95)
        ctx.fill()
        for x in range(0, W, 6):  # foam on the crests
            y = base + amp * math.sin(x / 55 + k * 1.7)
            if math.sin(x / 55 + k * 1.7) < -0.6:
                ctx.arc(x, y + 2, 6, 0, TAU)
                ctx.set_source_rgba(1, 1, 1, 0.8)
                ctx.fill()
    # beach ball in the bottom-right corner
    bx, by, r = W - 115, H - 200, 85
    colours = [rgb("#ff595e"), rgb("#ffffff"), rgb("#1982c4"), rgb("#ffffff"), rgb("#ffca3a"), rgb("#ffffff")]
    for k, c in enumerate(colours):
        a0, a1 = k * TAU / 6 - 0.4, (k + 1) * TAU / 6 - 0.4
        ctx.move_to(bx, by)
        ctx.arc(bx, by, r, a0, a1)
        ctx.close_path()
        ctx.set_source_rgba(*c)
        ctx.fill()
    g = cairo.RadialGradient(bx - r * 0.35, by - r * 0.35, 2, bx, by, r)
    g.add_color_stop_rgba(0, 1, 1, 1, 0.55)
    g.add_color_stop_rgba(0.6, 1, 1, 1, 0)
    g.add_color_stop_rgba(1, 0, 0, 0, 0.3)
    ctx.arc(bx, by, r, 0, TAU)
    ctx.set_source(g)
    ctx.fill()
    save(surf, "summer-sun")


def cobweb(ctx, cx, cy, start, end, R, rnd):
    spokes = 9
    angles = [start + (end - start) * i / (spokes - 1) for i in range(spokes)]
    ctx.set_source_rgba(1, 1, 1, 0.85)
    ctx.set_line_width(4)
    for a in angles:
        ctx.move_to(cx, cy)
        ctx.line_to(cx + math.cos(a) * R, cy + math.sin(a) * R)
    ctx.stroke()
    ctx.set_line_width(3)
    r = 34
    while r < R:
        for a, b in zip(angles, angles[1:]):
            p = (cx + math.cos(a) * r, cy + math.sin(a) * r)
            q = (cx + math.cos(b) * r, cy + math.sin(b) * r)
            mid = (a + b) / 2
            sag = r * 0.82
            ctx.move_to(*p)
            ctx.curve_to(cx + math.cos(mid) * sag, cy + math.sin(mid) * sag, cx + math.cos(mid) * sag, cy + math.sin(mid) * sag, *q)
        ctx.stroke()
        r += rnd.uniform(34, 46)


def spider(ctx, x, y, s):
    ctx.set_source_rgba(0.05, 0.05, 0.05, 1)
    ctx.set_line_width(s * 0.12)
    for side in (-1, 1):
        for k in range(4):
            a = (-0.6 + k * 0.4)
            ctx.move_to(x, y)
            kx, ky = x + side * s * 0.9 * math.cos(a), y + s * 0.9 * math.sin(a) - s * 0.3
            ctx.curve_to(kx, ky, kx, ky, x + side * s * 1.4 * math.cos(a), y + s * 1.25 * math.sin(a) + s * 0.4)
        ctx.stroke()
    ctx.arc(x, y + s * 0.2, s * 0.5, 0, TAU)
    ctx.fill()
    ctx.arc(x, y - s * 0.35, s * 0.3, 0, TAU)
    ctx.fill()
    for dx in (-0.12, 0.12):
        ctx.arc(x + dx * s, y - s * 0.4, s * 0.07, 0, TAU)
        ctx.set_source_rgba(1, 0.3, 0.1, 1)
        ctx.fill()
        ctx.set_source_rgba(0.05, 0.05, 0.05, 1)


def bat(ctx, x, y, s, rot):
    ctx.save()
    ctx.translate(x, y)
    ctx.rotate(rot)
    ctx.scale(s / 50, s / 50 * 1.6)
    ctx.move_to(0, -6)
    ctx.curve_to(8, -14, 22, -18, 50, -12)
    ctx.curve_to(40, -6, 38, 2, 40, 8)
    ctx.curve_to(32, 2, 26, 4, 22, 10)
    ctx.curve_to(16, 4, 10, 6, 4, 12)
    ctx.line_to(0, 8)
    ctx.line_to(-4, 12)
    ctx.curve_to(-10, 6, -16, 4, -22, 10)
    ctx.curve_to(-26, 4, -32, 2, -40, 8)
    ctx.curve_to(-38, 2, -40, -6, -50, -12)
    ctx.curve_to(-22, -18, -8, -14, 0, -6)
    ctx.close_path()
    ctx.set_source_rgba(0.04, 0.02, 0.06, 0.95)
    ctx.fill()
    ctx.move_to(-5, -6)
    ctx.line_to(-7, -14)
    ctx.line_to(-2, -9)
    ctx.line_to(2, -9)
    ctx.line_to(7, -14)
    ctx.line_to(5, -6)
    ctx.fill()
    ctx.restore()


def pumpkin(ctx, x, y, s, face=True):
    lobes = [(-0.55, 0.5), (0.55, 0.5), (-0.28, 0.62), (0.28, 0.62), (0, 0.66)]
    for dx, rx in lobes:
        ctx.save()
        ctx.translate(x + dx * s, y)
        ctx.scale(rx * s, 0.78 * s)
        ctx.arc(0, 0, 1, 0, TAU)
        ctx.restore()
        g = cairo.RadialGradient(x + dx * s - s * 0.15, y - s * 0.3, 2, x + dx * s, y, s * 0.9)
        g.add_color_stop_rgba(0, *rgb("#ffb347"))
        g.add_color_stop_rgba(0.6, *rgb("#f57c00"))
        g.add_color_stop_rgba(1, *rgb("#a84300"))
        ctx.set_source(g)
        ctx.fill()
    ctx.move_to(x - s * 0.06, y - s * 0.7)
    ctx.curve_to(x - s * 0.05, y - s * 0.95, x + s * 0.1, y - s * 1.05, x + s * 0.2, y - s * 1.05)
    ctx.line_to(x + s * 0.12, y - s * 0.68)
    ctx.close_path()
    ctx.set_source_rgba(*rgb("#4e6b1f"))
    ctx.fill()
    if face:
        glow = rgb("#ffe066")
        for side in (-1, 1):  # triangle eyes
            ctx.move_to(x + side * s * 0.38, y - s * 0.1)
            ctx.line_to(x + side * s * 0.14, y - s * 0.1)
            ctx.line_to(x + side * s * 0.26, y - s * 0.36)
            ctx.close_path()
        ctx.move_to(x - s * 0.08, y + s * 0.02)
        ctx.line_to(x + s * 0.08, y + s * 0.02)
        ctx.line_to(x, y - s * 0.12)
        ctx.close_path()
        ctx.move_to(x - s * 0.5, y + s * 0.18)  # zigzag grin
        pts = [(-0.38, 0.38), (-0.26, 0.28), (-0.13, 0.42), (0, 0.3), (0.13, 0.42), (0.26, 0.28), (0.38, 0.38), (0.5, 0.18)]
        for px, py in pts:
            ctx.line_to(x + px * s, y + py * s)
        ctx.curve_to(x + s * 0.3, y + s * 0.6, x - s * 0.3, y + s * 0.6, x - s * 0.5, y + s * 0.18)
        ctx.close_path()
        ctx.set_source_rgba(*glow)
        ctx.fill()


def halloween():
    rnd = random.Random(31)
    surf, ctx = canvas()
    edge_glow(ctx, rgb("#3b0a57"), 210, 0.85)
    g = cairo.LinearGradient(0, H, 0, H - 260)  # orange glow from below
    g.add_color_stop_rgba(0, 1, 0.45, 0.05, 0.55)
    g.add_color_stop_rgba(1, 1, 0.45, 0.05, 0)
    ctx.rectangle(0, H - 260, W, 260)
    ctx.set_source(g)
    ctx.fill()
    cobweb(ctx, 0, 0, 0, math.pi / 2, 380, rnd)
    cobweb(ctx, W, 0, math.pi / 2, math.pi, 320, rnd)
    for sx, sy, L in ((190, 0, 400), (W - 150, 0, 300)):  # spiders on threads
        ctx.move_to(sx, sy)
        ctx.line_to(sx, sy + L)
        ctx.set_source_rgba(1, 1, 1, 0.75)
        ctx.set_line_width(2.5)
        ctx.stroke()
        spider(ctx, sx, sy + L + 22, 36)
    for _ in range(7):
        side = rnd.random() < 0.5
        x = rnd.uniform(40, 150) if side else rnd.uniform(W - 150, W - 40)
        bat(ctx, x, rnd.uniform(480, 1050), rnd.uniform(70, 115), rnd.uniform(-0.4, 0.4))
    # pumpkins in both bottom corners
    pumpkin(ctx, 130, H - 115, 120)
    pumpkin(ctx, 300, H - 70, 70, face=False)
    pumpkin(ctx, W - 130, H - 118, 125)
    pumpkin(ctx, W - 305, H - 68, 66)
    save(surf, "halloween-cobwebs")


ALL = {"christmas": christmas, "winter": winter, "new-year": new_year, "valentine": valentine,
       "easter": easter, "summer": summer, "halloween": halloween}

if __name__ == "__main__":
    for name in sys.argv[1:] or ALL:
        ALL[name]()
        print("drew", name)
