"""Core logic tests: templating, conditions, overlay choice, render robustness."""
import io
import sys
from datetime import date
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import render  # noqa: E402
from app.designs import default_overlays, seasonal_overlays  # noqa: E402
from app.sources import TYPES  # noqa: E402
from app.templating import check, choose, easter, fill, in_season, matches, normalise_active  # noqa: E402

TODAY = date(2026, 12, 18)  # a Friday


# ------------------------------------------------------------------ templating
@pytest.mark.parametrize("text,fields,out", [
    ("Season {sonarr.premiere_season} {sonarr.premiere_in|when}", {"sonarr.premiere_season": 3, "sonarr.premiere_in": 5}, "Season 3 in 5 days"),
    ("{sonarr.premiere_in|when}", {"sonarr.premiere_in": 0}, "today"),
    ("{sonarr.premiere_in|when}", {"sonarr.premiere_in": 1}, "tomorrow"),
    ("{sonarr.episode_ago|when}", {"sonarr.episode_ago": 1}, "yesterday"),
    ("{sonarr.episode_ago|when}", {"sonarr.episode_ago": 4}, "4 days ago"),
    ("{sonarr.premiere_in|date}", {"sonarr.premiere_in": 5}, "WED 23 DEC"),
    ("{sonarr.episode_ago|date}", {"sonarr.episode_ago": 3}, "TUE 15 DEC"),
    ("{sonarr.premiere_in|month}", {"sonarr.premiere_in": 20}, "JANUARY 2027"),
    ("{sonarr.premiere_in|date_long}", {"sonarr.premiere_in": 5}, "23 DECEMBER"),
    ("{tracearr.viewers} {tracearr.viewers|plural:person:people}", {"tracearr.viewers": 1}, "1 person"),
    ("{tracearr.viewers} {tracearr.viewers|plural:person:people}", {"tracearr.viewers": 4}, "4 people"),
    ("{tracearr.rank|ordinal}", {"tracearr.rank": 2}, "2nd"),
    ("{tracearr.rank|ordinal}", {"tracearr.rank": 11}, "11th"),
    ("{tracearr.rank|ordinal}", {"tracearr.rank": 23}, "23rd"),
    ("{radarr.studio|default:Unknown}", {}, "Unknown"),
    ("{radarr.studio|default:Unknown}", {"radarr.studio": None}, "Unknown"),
    ("{radarr.tags|join: / }", {"radarr.tags": ["4k", "kids"]}, "4k / kids"),
    ("{radarr.tags}", {"radarr.tags": ["4k", "kids"]}, "4k, kids"),
    ("{radarr.downloaded}", {"radarr.downloaded": True}, "yes"),
    ("{tracearr.plays}", {"tracearr.plays": 3.0}, "3"),
    # a known field with no value must not leave braces on a poster
    ("Hi {tracearr.viewers}", {}, "Hi "),
    ("Hi {tracearr.viewers}", {"tracearr.viewers": None}, "Hi "),
    # unknown names are left alone so typos are visible in the editor
    ("{not.a.field}", {}, "{not.a.field}"),
    ("{bad", {}, "{bad"),
    ("", {}, ""),
    (None, {}, ""),
    ("{sonarr.premiere_in|nonsense}", {"sonarr.premiere_in": 5}, "5"),
    ("{sonarr.premiere_in|when}", {"sonarr.premiere_in": "abc"}, ""),
    ("{sonarr.premiere_in|date}", {"sonarr.premiere_in": None}, ""),
])
def test_fill(text, fields, out):
    assert fill(text, fields, TYPES, TODAY) == out


# ------------------------------------------------------------------ conditions
@pytest.mark.parametrize("cond,fields,ok", [
    ({"field": "a", "op": "lte", "value": "7"}, {"a": 7}, True),
    ({"field": "a", "op": "lte", "value": "7"}, {"a": 8}, False),
    ({"field": "a", "op": "lte", "value": "7"}, {}, False),
    ({"field": "a", "op": "lte", "value": ""}, {"a": 3}, False),
    ({"field": "a", "op": "between", "value": "3", "value2": "10"}, {"a": 3}, True),
    ({"field": "a", "op": "between", "value": "3", "value2": "10"}, {"a": 11}, False),
    ({"field": "a", "op": "between", "value": "3", "value2": ""}, {"a": 5}, False),
    ({"field": "t", "op": "contains", "value": "4K"}, {"t": ["4k", "kids"]}, True),
    ({"field": "t", "op": "contains", "value": "4"}, {"t": ["4k"]}, False),  # list items match whole
    ({"field": "t", "op": "contains", "value": "pix, a24"}, {"t": "A24 Films"}, True),  # text: substring
    ({"field": "t", "op": "not_contains", "value": "4k"}, {"t": []}, True),
    ({"field": "t", "op": "not_contains", "value": "4k"}, {}, True),
    ({"field": "t", "op": "one_of", "value": "season, series"}, {"t": "Series"}, True),
    ({"field": "t", "op": "eq", "value": "Ended"}, {"t": "ended"}, True),
    ({"field": "t", "op": "ne", "value": "ended"}, {}, True),
    ({"field": "a", "op": "exists"}, {"a": 0}, True),
    ({"field": "a", "op": "exists"}, {"a": []}, False),
    ({"field": "a", "op": "missing"}, {}, True),
    ({"field": "b", "op": "true"}, {"b": True}, True),
    ({"field": "b", "op": "true"}, {"b": False}, False),
    ({"field": "b", "op": "false"}, {}, True),
    ({"field": "a", "op": "eq", "value": "2"}, {"a": 2.0}, True),
    ({"field": "a", "op": "gt", "value": "x"}, {"a": 2}, False),
])
def test_check(cond, fields, ok):
    assert check(cond, fields) is ok


def test_matches_and_kind():
    ov = {"applies": "movie", "match": "all", "conditions": [{"field": "a", "op": "gte", "value": "1"}]}
    assert matches(ov, {"a": 2}, "movie")
    assert not matches(ov, {"a": 2}, "series")
    assert not matches({**ov, "conditions": []}, {"a": 2}, "movie")  # no rules never matches
    assert not matches({**ov, "conditions": [{"field": "", "op": "lte"}]}, {"a": 2}, "movie")
    anyov = {**ov, "match": "any", "conditions": [{"field": "a", "op": "gt", "value": 5}, {"field": "b", "op": "exists"}]}
    assert matches(anyov, {"a": 1, "b": "x"}, "movie")


def test_choose_slots_and_order():
    mk = lambda name, slot, enabled=True: {"name": name, "slot": slot, "enabled": enabled, "applies": "both",
                                          "conditions": [{"field": "a", "op": "exists"}]}
    ovs = [mk("off", "Top", False), mk("first", "Top"), mk("second", "top "), mk("corner", "Corner"), mk("noslot", "")]
    got = [o["name"] for o in choose(ovs, {"a": 1}, "movie")]
    assert got == ["first", "corner", "noslot"]


def test_choose_show_with():
    mk = lambda i, slot, with_=(): {"id": i, "name": i, "slot": slot, "enabled": True, "applies": "both",
                                    "show_with": list(with_), "conditions": [{"field": "a", "op": "exists"}]}
    names = lambda ovs: [o["name"] for o in choose(ovs, {"a": 1}, "movie")]
    assert names([mk("a", "Top"), mk("b", "Top"), mk("c", "Top")]) == ["a"]
    assert names([mk("a", "Top", ["b"]), mk("b", "Top"), mk("c", "Top")]) == ["a", "b"]  # either side can list the pair
    assert names([mk("a", "Top"), mk("b", "Top", ["a"]), mk("c", "Top", ["a"])]) == ["a", "b", "c"]  # linked to the winner is enough
    assert names([mk("a", "Top", ["b", "c"]), mk("b", "Top"), mk("c", "Top")]) == ["a", "b", "c"]
    assert names([mk("b", "Top", ["c"]), mk("a", "Top", ["c"]), mk("c", "Top")]) == ["b", "c"]  # a isn't linked to b, the winner


def test_default_overlays_are_valid():
    ovs = default_overlays()
    ids = [o["id"] for o in ovs]
    assert len(ids) == len(set(ids))
    for o in ovs:
        assert o["conditions"] or o.get("active"), o["name"]
        assert normalise_active(o.get("active")) == o.get("active"), o["name"]
        for c in o["conditions"]:
            assert c["field"] in TYPES, (o["name"], c["field"])
        for l in o["layers"]:
            for tok in __import__("re").findall(r"\{([a-z0-9_.]+)", l.get("text", "")):
                assert tok in TYPES, (o["name"], tok)


@pytest.mark.parametrize("year,sunday", [(2019, date(2019, 4, 21)), (2024, date(2024, 3, 31)), (2025, date(2025, 4, 20)),
                                         (2026, date(2026, 4, 5)), (2027, date(2027, 3, 28)), (2038, date(2038, 4, 25))])
def test_easter(year, sunday):
    assert easter(year) == sunday


@pytest.mark.parametrize("w,today,ok", [
    ({"from": "12-01", "to": "12-31"}, date(2026, 12, 1), True),
    ({"from": "12-01", "to": "12-31"}, date(2026, 12, 31), True),
    ({"from": "12-01", "to": "12-31"}, date(2026, 11, 30), False),
    ({"from": "12-26", "to": "01-02"}, date(2026, 12, 30), True),  # wraps the new year
    ({"from": "12-26", "to": "01-02"}, date(2027, 1, 2), True),
    ({"from": "12-26", "to": "01-02"}, date(2027, 1, 3), False),
    ({"from": "12-26", "to": "01-02"}, date(2026, 7, 1), False),
    ({"from": "02-29", "to": "02-29"}, date(2028, 2, 29), True),
    ({"from": "easter-2", "to": "easter+1"}, date(2026, 4, 3), True),  # Good Friday 2026
    ({"from": "easter-2", "to": "easter+1"}, date(2026, 4, 6), True),  # Easter Monday
    ({"from": "easter-2", "to": "easter+1"}, date(2026, 4, 7), False),
    ({"from": "easter-2", "to": "easter+1"}, date(2027, 3, 26), True),  # moves with the year
    (None, date(2026, 7, 1), True),
    ({"from": "13-01", "to": "12-01"}, date(2026, 7, 1), False),  # unreadable: never on
])
def test_in_season(w, today, ok):
    assert in_season(w, today) is ok


def test_normalise_active():
    assert normalise_active({"from": "1-5", "to": " Easter + 1 "}) == {"from": "01-05", "to": "easter+1"}
    assert normalise_active({"from": "easter-0", "to": "easter"}) == {"from": "easter", "to": "easter"}
    assert normalise_active(None) is None and normalise_active({}) is None
    for bad in ({"from": "02-30", "to": "03-01"}, {"from": "12-01"}, {"from": "dec 1", "to": "12-31"}, "12-01", {"from": "easter+99", "to": "12-31"}):
        with pytest.raises(ValueError):
            normalise_active(bad)


def test_active_dates_with_rules():
    ov = {"applies": "both", "match": "all", "active": {"from": "12-01", "to": "12-31"}, "enabled": True, "slot": "Corner",
          "conditions": [{"field": "a", "op": "exists"}]}
    dec, jun = date(2026, 12, 20), date(2026, 6, 1)
    assert matches(ov, {"a": 1}, "movie", dec)
    assert not matches(ov, {}, "movie", dec)  # rules still apply in season
    assert not matches(ov, {"a": 1}, "movie", jun)
    bare = {**ov, "conditions": []}
    assert matches(bare, {}, "series", dec)  # dates alone: every title
    assert not matches(bare, {}, "series", jun)
    assert not matches({**bare, "applies": "movie"}, {}, "series", dec)
    later = {**ov, "name": "later", "active": None}
    assert [o.get("name") for o in choose([{**bare, "name": "xmas"}, later], {"a": 1}, "movie", dec)] == ["xmas"]
    assert [o.get("name") for o in choose([{**bare, "name": "xmas"}, later], {"a": 1}, "movie", jun)] == ["later"]


def test_seasonal_pack():
    from app import store
    pack = seasonal_overlays()
    assert {o["name"] for o in pack} >= {"Christmas", "New Year", "Easter", "Halloween", "Valentine's"}
    assert all(o["active"] and not o["enabled"] and o["slot"] == "Season" for o in pack)
    for o in pack:  # each one's decoration ships with Placarrd
        assets = [l["asset"] for l in o["layers"] if l["type"] == "image"]
        assert assets and all(store.asset_path(a) for a in assets), o["name"]
    names = [o["name"] for o in default_overlays()]
    assert names[-len(pack):] == [o["name"] for o in pack]  # last, so everything else draws over the frame
    on = [{**o, "enabled": True} for o in pack]
    pick = lambda d: [o["name"] for o in choose(on, {}, "movie", d)]
    assert pick(date(2026, 12, 20)) == ["Christmas"]
    assert pick(date(2026, 12, 31)) == ["New Year"]
    assert pick(date(2027, 1, 20)) == ["Winter"]
    assert pick(date(2026, 10, 10)) == ["Halloween"]
    assert pick(date(2027, 3, 28)) == ["Easter"]
    assert pick(date(2026, 6, 1)) == []
    # dates don't overlap, so the slot never has to pick between two of them
    d, seen = date(2027, 1, 1), []
    while d.year == 2027:
        assert len(pick(d)) <= 1, d
        d += __import__("datetime").timedelta(days=1)


def test_seasonal_frame_renders(tmp_path, monkeypatch):
    from app import store
    monkeypatch.setattr(store, "DATA", tmp_path)
    xmas = seasonal_overlays()[0]
    out = Image.open(io.BytesIO(render.render_to_jpeg(_img(500, 750), xmas["layers"], {})))
    plain = Image.open(io.BytesIO(render.render_to_jpeg(_img(500, 750), [], {})))
    edge = lambda im: im.convert("RGB").crop((0, 0, 20, im.height)).getcolors(1 << 20)
    assert len(edge(out)) > len(edge(plain))  # the frame is drawn
    assert out.convert("RGB").getpixel((out.width // 2, out.height // 2)) == plain.convert("RGB").getpixel((plain.width // 2, plain.height // 2))


# ------------------------------------------------------------------ render
def _img(w, h, mode="RGB", fmt="JPEG"):
    b = io.BytesIO()
    Image.new(mode, (w, h), (40, 60, 80) if mode == "RGB" else (40, 60, 80, 128)).save(b, fmt)
    return b.getvalue()


ALL_LAYERS = [l for o in default_overlays() for l in o["layers"]]


@pytest.mark.parametrize("w,h,mode,fmt", [
    (1000, 1500, "RGB", "JPEG"), (680, 1000, "RGB", "JPEG"), (2000, 3000, "RGB", "PNG"),
    (1920, 1080, "RGB", "JPEG"),  # landscape art gets cropped to a poster
    (300, 1500, "RGB", "JPEG"), (1000, 1500, "RGBA", "PNG"), (1000, 1500, "RGB", "WEBP"),
    (1000, 1500, "P", "PNG"), (4000, 6000, "RGB", "JPEG"), (10, 15, "RGB", "PNG"),
])
def test_render_any_poster(w, h, mode, fmt):
    src = _img(w, h, mode if mode != "P" else "RGB", fmt) if mode != "P" else (lambda b: (Image.new("P", (w, h)).save(b, "PNG"), b.getvalue())[1])(io.BytesIO())
    out = render.render_to_jpeg(src, ALL_LAYERS, {"sonarr.premiere_in": 3})
    im = Image.open(io.BytesIO(out))
    assert im.format == "JPEG"
    assert abs(im.size[0] / im.size[1] - 2 / 3) < 0.01
    assert len(out) < 10 * 1024 * 1024  # Silo's upload limit


@pytest.mark.parametrize("layer", [
    {"type": "rect", "x": 10, "y": 10, "w": 0, "h": 0, "fill": "#fff"},
    {"type": "rect", "x": 10, "y": 10, "w": -50, "h": -20, "fill": "#fff", "radius": 999},
    {"type": "ellipse", "x": 10, "y": 10, "w": 0, "h": 100, "fill": "#fff"},
    {"type": "gradient", "x": 0, "y": 0, "w": 1000, "h": 0, "fill": "#000"},
    {"type": "text", "x": 0, "y": 0, "w": 0, "h": 0, "text": "hello"},
    {"type": "text", "x": 0, "y": 0, "w": 400, "h": 100, "text": ""},
    {"type": "text", "x": 0, "y": 0, "w": 400, "h": 100, "text": "x" * 500, "font_size": 400},
    {"type": "text", "x": 0, "y": 0, "w": 400, "h": 100, "text": "ÉLÈVE · Ñandú · Привет · 東京 · 🎬", "font_size": 40},
    {"type": "text", "x": 0, "y": 0, "w": 400, "h": 100, "text": "tab\tnew\nline", "font_size": 40},
    {"type": "text", "x": 5000, "y": -5000, "w": 400, "h": 100, "text": "offscreen", "rotation": 370},
    {"type": "text", "x": 0, "y": 0, "w": 400, "h": 100, "text": "big", "font_size": 0},
    {"type": "text", "x": 0, "y": 0, "w": 400, "h": 100, "text": "neg", "font_size": -10, "letter_spacing": -2000},
    {"type": "text", "x": 0, "y": 0, "w": 400, "h": 100, "text": "font", "font": "nope", "font_weight": "abc"},
    {"type": "rect", "x": 0, "y": 0, "w": 100, "h": 100, "fill": "not a colour", "stroke": "#zzz", "stroke_width": 4},
    {"type": "rect", "x": 0, "y": 0, "w": 100, "h": 100, "fill": "#abc", "opacity": 5},
    {"type": "rect", "x": 0, "y": 0, "w": 100, "h": 100, "fill": "#abc", "opacity": -1},
    {"type": "rect", "x": "12", "y": None, "w": "100", "h": 100, "fill": "#abcdef80"},
    {"type": "mystery", "x": 0, "y": 0, "w": 100, "h": 100},
    {"type": "text"},
])
def test_render_hostile_layers(layer):
    out = render.render_to_jpeg(_img(1000, 1500), [layer], {})
    assert Image.open(io.BytesIO(out)).size == (1000, 1500)


def test_render_rejects_garbage_bytes():
    with pytest.raises(Exception):
        render.render_to_jpeg(b"not an image", [], {})


def test_border_frames_a_smaller_poster_with_text_bands():
    import io as _io
    from PIL import Image
    from app import render

    b = {"type": "border", "id": "b", "fill": "#0000FF", "thickness": 30,
         "bottom": {"text": "New\n\nAdded {x}", "lines": [{"color": "#FFFFFF", "size": 110}, {}, {"color": "#E3A33C", "size": 56}]}}
    lay = render.border_layout(render.merge_borders([b]), {"x": "today"})
    px, py, pw, ph = lay["poster"]
    assert abs(ph - pw * 1.5) < 0.01 and px >= 30 and py >= 30 - 0.01  # whole poster, 2:3, inside the frame
    assert [t["text"] for t in lay["texts"]] == ["New", "Added today"]  # the blank line is a gap
    assert lay["texts"][1]["color"] == "#E3A33C" and lay["texts"][1]["font_size"] == 56
    assert all(t["y"] >= py + ph for t in lay["texts"])  # below the poster

    # no text: just the frame all round
    plain = render.border_layout(render.merge_borders([{"type": "border", "thickness": 40}]), {})
    assert plain["poster"][1] >= 40 and not plain["texts"]
    # a top-slot and a bottom-slot border share one frame
    both = render.merge_borders([b, {"type": "border", "fill": "#123456", "top": {"text": "#2"}}])
    assert both["fill"] == "#123456" and both["top"]["text"] == "#2" and both["bottom"]["text"].startswith("New")
    # a wall of text can't squash the poster below half the canvas
    huge = render.border_layout(render.merge_borders([{"type": "border", "bottom": {"text": "\n".join("x" * 20), "font_size": 300}}]), {})
    assert huge["poster"][3] >= render.MIN_POSTER_H - 0.01

    src = Image.new("RGB", (600, 900), (200, 30, 30))
    buf = _io.BytesIO()
    src.save(buf, "PNG")
    out = Image.open(_io.BytesIO(render.render_to_jpeg(buf.getvalue(), [b], {"x": "today"}))).convert("RGB")
    assert out.size == (1000, 1500)
    assert out.getpixel((500, 600))[0] > 150  # the poster
    for xy in ((10, 600), (500, 10), (10, 1490)):  # the frame round it
        px_ = out.getpixel(xy)
        assert px_[2] > 200 and px_[0] < 60, (xy, px_)
