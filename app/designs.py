"""Starter overlays. Every one is an ordinary, editable overlay: rules, text and design."""
from __future__ import annotations

import copy
import uuid

AMBER, RED, TEAL, BONE, INK, PLUM = "#E3A33C", "#C9432C", "#3E9C94", "#F2EDE4", "#111111", "#7A5CC2"


def _id():
    return uuid.uuid4().hex[:8]


def ribbon(text: str, fill: str, color: str = INK) -> list[dict]:
    geo = {"x": 280, "y": 185, "w": 920, "h": 150, "rotation": 45}
    return [
        {"id": _id(), "name": "Ribbon", "type": "rect", **geo, "fill": fill, "radius": 0,
         "stroke": "#000000", "stroke_width": 0, "opacity": 1, "visible": True},
        {"id": _id(), "name": "Label", "type": "text", **geo, "text": text, "font": "narrow",
         "font_weight": 700, "font_size": 92, "letter_spacing": 30, "color": color,
         "align": "center", "uppercase": True, "fit": True, "padding": 185, "opacity": 1, "visible": True},
    ]


def band(main: str, sub: str, accent: str) -> list[dict]:
    return [
        {"id": _id(), "name": "Fade", "type": "gradient", "x": 0, "y": 980, "w": 1000, "h": 320,
         "fill": "#000000", "from_opacity": 0, "to_opacity": 0.75, "rotation": 0, "opacity": 1, "visible": True},
        {"id": _id(), "name": "Band", "type": "rect", "x": 0, "y": 1290, "w": 1000, "h": 210,
         "fill": "#0E0D0C", "radius": 0, "stroke_width": 0, "stroke": "#000000", "rotation": 0, "opacity": 0.94, "visible": True},
        {"id": _id(), "name": "Accent rule", "type": "rect", "x": 0, "y": 1290, "w": 1000, "h": 12,
         "fill": accent, "radius": 0, "stroke_width": 0, "stroke": "#000000", "rotation": 0, "opacity": 1, "visible": True},
        {"id": _id(), "name": "Headline", "type": "text", "x": 30, "y": 1314, "w": 940, "h": 104, "text": main,
         "font": "narrow", "font_weight": 700, "font_size": 104, "letter_spacing": 10, "color": BONE, "align": "center",
         "uppercase": True, "fit": True, "padding": 0, "rotation": 0, "opacity": 1, "visible": True},
        {"id": _id(), "name": "Detail", "type": "text", "x": 30, "y": 1424, "w": 940, "h": 54, "text": sub,
         "font": "narrow", "font_weight": 700, "font_size": 52, "letter_spacing": 80, "color": accent, "align": "center",
         "uppercase": True, "fit": True, "padding": 0, "rotation": 0, "opacity": 1, "visible": True},
    ]


def _label(name: str, text: str, fill: str, color: str, geo: dict, radius: float, size: float, weight: int,
           spacing: float, pad: float, opacity: float = 1) -> list[dict]:
    """A shape with a label on it. The shape hugs the text, so short labels get short shapes;
    geo's width is the most it grows to before the text starts shrinking."""
    tid = _id()
    return [
        {"id": _id(), "name": name, "type": "rect", **geo, "fill": fill, "radius": radius, "stroke": "#000000",
         "stroke_width": 0, "rotation": 0, "opacity": opacity, "visible": True, "hug": tid},
        {"id": tid, "name": "Label", "type": "text", **geo, "text": text, "font": "narrow", "font_weight": weight,
         "font_size": size, "letter_spacing": spacing, "color": color, "align": "left", "uppercase": True, "fit": True,
         "padding": pad, "rotation": 0, "opacity": 1, "visible": True},
    ]


def pill(text: str, fill: str, color: str, y: int = 30, x: int = 30, w: int = 940) -> list[dict]:
    return _label("Pill", text, fill, color, {"x": x, "y": y, "w": w, "h": 150}, 75, 100, 700, 20, 56, 0.94)


def tag(text: str, fill: str, color: str) -> list[dict]:
    return _label("Tag", text, fill, color, {"x": 30, "y": 200, "w": 600, "h": 140}, 12, 100, 700, 40, 34)


def badge(text: str, fill: str, color: str) -> list[dict]:
    return _label("Badge", text, fill, color, {"x": 30, "y": 360, "w": 400, "h": 140}, 14, 104, 700, 20, 30)


def plate(text: str, fill: str, color: str, y: int = 520, w: int = 620) -> list[dict]:
    """A wider badge for longer labels such as 4K DV ATMOS or IMDB 8.1."""
    return _label("Plate", text, fill, color, {"x": 30, "y": y, "w": w, "h": 130}, 14, 96, 700, 20, 30)


def festive_ribbon(text: str, fill: str, trim: str, color: str) -> list[dict]:
    """A corner ribbon with a thin trim line inset along both edges, for the seasonal pack."""
    geo = {"x": 280, "y": 175, "w": 920, "h": 170, "rotation": 45}
    return [
        {"id": _id(), "name": "Ribbon", "type": "rect", **geo, "fill": fill, "radius": 0,
         "stroke": "#000000", "stroke_width": 0, "opacity": 1, "visible": True},
        {"id": _id(), "name": "Trim", "type": "rect", "x": 280, "y": 191, "w": 920, "h": 138, "rotation": 45,
         "fill": fill, "fill_enabled": False, "radius": 0, "stroke": trim, "stroke_width": 9, "opacity": 1, "visible": True},
        {"id": _id(), "name": "Label", "type": "text", **geo, "text": text, "font": "narrow",
         "font_weight": 700, "font_size": 100, "letter_spacing": 20, "color": color,
         "align": "center", "uppercase": True, "fit": True, "padding": 180, "opacity": 1, "visible": True},
    ]


def C(field, op, value="", value2=""):
    return {"field": field, "op": op, "value": value, "value2": value2}


def ov(name, slot, applies, conds, layers, match="all", enabled=True, sample=None, active=None):
    out = {"id": _id(), "name": name, "enabled": enabled, "slot": slot, "applies": applies,
           "match": match, "conditions": conds, "layers": layers, "sample": sample or {}}
    if active:
        out["active"] = {"from": active[0], "to": active[1]}
    return out


def _genre(*names: str) -> list[dict]:
    """Any of these genres, from Silo, Radarr or Sonarr (use with match="any")."""
    want = ",".join(names)
    return [C("silo.genres", "contains", want), C("radarr.genres", "contains", want), C("sonarr.genres", "contains", want)]


def seasonal_overlays(enabled: bool = False) -> list[dict]:
    """The seasonal pack: corner ribbons that switch themselves on and off with their active dates, every year.
    They sit in the corner slot after the finale and new-season ribbons, so those still win on the titles they're for.
    Off until picked, so nobody's posters change on the first of the month without asking."""
    return [
        ov("Christmas", "Corner", "both", [], festive_ribbon("Christmas", "#B3202A", "#E8C15A", BONE),
           enabled=enabled, active=("12-01", "12-27")),
        ov("New Year", "Corner", "both", [], festive_ribbon("New Year", "#111111", "#E8C15A", "#E8C15A"),
           enabled=enabled, active=("12-28", "01-02")),
        ov("Date night", "Corner", "both", _genre("romance"), festive_ribbon("Date night", "#D63A64", "#F7C6D3", BONE),
           match="any", enabled=enabled, active=("02-07", "02-14"), sample={"silo.genres": ["Romance"]}),
        ov("Easter", "Corner", "both", [], festive_ribbon("Easter", "#F4D35E", "#7A5CC2", "#3B2A66"),
           enabled=enabled, active=("easter-2", "easter+1")),
        ov("School's out", "Corner", "both", _genre("family", "animation"), festive_ribbon("School's out", "#2BA6B5", "#FFD23F", BONE),
           match="any", enabled=enabled, active=("07-15", "08-31"), sample={"silo.genres": ["Family"]}),
        ov("Halloween", "Corner", "both", _genre("horror"), festive_ribbon("Halloween", "#EE7A1A", "#111111", INK),
           match="any", enabled=enabled, active=("10-01", "10-31"), sample={"silo.genres": ["Horror"]}),
    ]


def missing_overlay() -> dict:
    """For placeholders of titles a list collection is missing (their label, like Request needed)."""
    return ov("Not in library", "Bottom", "both", [C("placeholder.active", "true"), C("placeholder.reason", "exists")],
              band("{placeholder.reason}", "On a list you follow", PLUM))


def coming_soon_overlays() -> list[dict]:
    """For coming-soon placeholders. They go first so they win the bottom band."""
    return [
        ov("Coming soon", "Bottom", "both",
           [C("placeholder.active", "true"), C("placeholder.release_in", "exists")],
           band("Coming soon", "{placeholder.release_label} {placeholder.release_in|date}", AMBER)),
        ov("On its way", "Bottom", "both",
           [C("placeholder.active", "true"), C("placeholder.release_in", "missing"), C("placeholder.reason", "missing")],
           band("Coming soon", "On its way", AMBER)),
    ]


def default_overlays() -> list[dict]:
    """Order is priority: within a slot the first match wins."""
    return copy.deepcopy([
        missing_overlay(),
        *coming_soon_overlays(),
        # ---- bottom band ------------------------------------------------------
        ov("Leaving soon", "Bottom", "both", [C("maintainerr.delete_in", "lte", 14)],
           band("Leaving {maintainerr.delete_in|when}", "Watch before {maintainerr.delete_in|date}", RED)),
        ov("Finale countdown", "Bottom", "series",
           [C("sonarr.finale_in", "lte", 7), C("sonarr.finale_type", "one_of", "season,series")],
           band("Finale {sonarr.finale_in|when}", "Season {sonarr.finale_season} · {sonarr.finale_in|date}", RED)),
        ov("Season countdown", "Bottom", "series", [C("sonarr.premiere_in", "lte", 30)],
           band("Season {sonarr.premiere_season} {sonarr.premiere_in|when}", "{sonarr.premiere_in|date}", AMBER)),
        ov("Digital release countdown", "Bottom", "movie", [C("radarr.digital_in", "lte", 14)],
           band("Out {radarr.digital_in|when}", "{radarr.digital_in|date}", AMBER), enabled=False),
        ov("Just added", "Bottom", "movie", [C("radarr.added_ago", "lte", 7), C("radarr.downloaded", "true")],
           band("Added {radarr.added_ago|recent}", "Ready to watch", TEAL)),
        # ---- corner ribbon ----------------------------------------------------
        ov("Series finale", "Corner", "series",
           [C("sonarr.finale_ago", "lte", 7), C("sonarr.aired_finale_type", "eq", "series")], ribbon("Series finale", INK, BONE)),
        ov("Season finale", "Corner", "series",
           [C("sonarr.finale_ago", "lte", 7), C("sonarr.aired_finale_type", "eq", "season")], ribbon("Season finale", RED, BONE)),
        ov("New series", "Corner", "series",
           [C("sonarr.premiered_ago", "lte", 21), C("sonarr.premiered_season", "eq", 1)], ribbon("New series", TEAL, BONE)),
        ov("New season", "Corner", "series",
           [C("sonarr.premiered_ago", "lte", 21), C("sonarr.premiered_season", "gt", 1)], ribbon("New season", AMBER)),
        # ---- seasonal pack: same corner, only between their dates ----------------------
        *seasonal_overlays(),

        # ---- top pill ---------------------------------------------------------
        ov("Trending on the server", "Top", "both", [C("tracearr.rank", "lte", 10), C("tracearr.viewers", "gte", 2)],
           pill("#{tracearr.rank} on the server", PLUM, BONE)),
        ov("People watched", "Top", "both", [C("tracearr.viewers", "gte", 3)],
           pill("{tracearr.viewers} {tracearr.viewers|plural:person:people} watched", INK, BONE)),
        ov("Trending on TMDB", "Top", "both", [C("tmdb.trending_rank", "lte", 20)],
           pill("Trending this week", BONE, INK)),
        ov("New episode", "Top", "series", [C("sonarr.episode_ago", "lte", 7)], pill("New episode", BONE, INK)),
        ov("Returning", "Top", "series", [C("sonarr.premiere_in", "between", 31, 365)],
           pill("Season {sonarr.premiere_season} · {sonarr.premiere_in|month}", INK, BONE)),
        ov("Ended", "Top", "series", [C("sonarr.status", "eq", "ended")],
           pill("Ended", "#2A2826", "#B9B2A6"), enabled=False),
        # ---- small tag, top left ---------------------------------------------
        ov("New on Silo", "Tag", "both", [C("silo.added_ago", "lte", 7)], tag("New", AMBER, INK)),
        ov("Recently released", "Tag", "both", [C("silo.released_ago", "lte", 60)], tag("Fresh", BONE, INK), enabled=False),
        # ---- small badge ------------------------------------------------------
        # off by default: Silo's own card badges can show quality and ratings live
        ov("Quality", "Badge", "both", [C("silo.resolution", "gte", 2160), C("silo.hdr", "exists"), C("silo.atmos", "true")],
           plate("{silo.format}", INK, BONE, y=360), match="any", enabled=False,
           sample={"silo.format": "4K DV Atmos", "silo.resolution": 2160, "silo.hdr": "Dolby Vision", "silo.atmos": True}),
        ov("4K tag", "Badge", "both", [C("radarr.tags", "contains", "4k"), C("sonarr.tags", "contains", "4k")],
           badge("4K", BONE, INK), match="any"),
        # ---- ratings, below the badge -------------------------------------------
        ov("IMDb rating", "Rating", "both", [C("silo.rating_imdb", "gte", 7.5)],
           plate("IMDb {silo.rating_imdb}", "#F5C518", INK), enabled=False, sample={"silo.rating_imdb": 8.1}),
        ov("Rotten Tomatoes", "Rating", "both", [C("silo.rating_rt_critic", "gte", 75)],
           plate("RT {silo.rating_rt_critic}%", RED, BONE), enabled=False, sample={"silo.rating_rt_critic": 94}),
    ])


