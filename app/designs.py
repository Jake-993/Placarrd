"""Starter overlays. Every one is an ordinary, editable overlay: rules, text and design."""
from __future__ import annotations

import copy
import uuid

AMBER, RED, TEAL, BONE, INK, PLUM = "#E3A33C", "#C9432C", "#3E9C94", "#F2EDE4", "#111111", "#7A5CC2"


def _id():
    return uuid.uuid4().hex[:8]


def ribbon(text: str, fill: str, color: str = INK) -> list[dict]:
    geo = {"x": 340, "y": 178, "w": 900, "h": 84, "rotation": 45}
    return [
        {"id": _id(), "name": "Ribbon", "type": "rect", **geo, "fill": fill, "radius": 0,
         "stroke": "#000000", "stroke_width": 0, "opacity": 1, "visible": True},
        {"id": _id(), "name": "Label", "type": "text", **geo, "text": text, "font": "inter",
         "font_weight": 900, "font_size": 38, "letter_spacing": 140, "color": color,
         "align": "center", "uppercase": True, "fit": True, "padding": 190, "opacity": 1, "visible": True},
    ]


def band(main: str, sub: str, accent: str) -> list[dict]:
    return [
        {"id": _id(), "name": "Fade", "type": "gradient", "x": 0, "y": 1060, "w": 1000, "h": 300,
         "fill": "#000000", "from_opacity": 0, "to_opacity": 0.75, "rotation": 0, "opacity": 1, "visible": True},
        {"id": _id(), "name": "Band", "type": "rect", "x": 0, "y": 1340, "w": 1000, "h": 160,
         "fill": "#0E0D0C", "radius": 0, "stroke_width": 0, "stroke": "#000000", "rotation": 0, "opacity": 0.94, "visible": True},
        {"id": _id(), "name": "Accent rule", "type": "rect", "x": 0, "y": 1340, "w": 1000, "h": 10,
         "fill": accent, "radius": 0, "stroke_width": 0, "stroke": "#000000", "rotation": 0, "opacity": 1, "visible": True},
        {"id": _id(), "name": "Headline", "type": "text", "x": 40, "y": 1368, "w": 920, "h": 66, "text": main,
         "font": "inter", "font_weight": 900, "font_size": 60, "letter_spacing": 40, "color": BONE, "align": "center",
         "uppercase": True, "fit": True, "padding": 0, "rotation": 0, "opacity": 1, "visible": True},
        {"id": _id(), "name": "Detail", "type": "text", "x": 40, "y": 1438, "w": 920, "h": 40, "text": sub,
         "font": "inter", "font_weight": 600, "font_size": 26, "letter_spacing": 320, "color": accent, "align": "center",
         "uppercase": True, "fit": True, "padding": 0, "rotation": 0, "opacity": 1, "visible": True},
    ]


def pill(text: str, fill: str, color: str, y: int = 40, x: int = 36, w: int = 470) -> list[dict]:
    geo = {"x": x, "y": y, "w": w, "h": 66}
    return [
        {"id": _id(), "name": "Pill", "type": "rect", **geo, "fill": fill, "radius": 33, "stroke": "#000000",
         "stroke_width": 0, "rotation": 0, "opacity": 0.92, "visible": True},
        {"id": _id(), "name": "Label", "type": "text", **geo, "text": text, "font": "inter", "font_weight": 800,
         "font_size": 28, "letter_spacing": 140, "color": color, "align": "left", "uppercase": True, "fit": True,
         "padding": 30, "rotation": 0, "opacity": 1, "visible": True},
    ]


def badge(text: str, fill: str, color: str) -> list[dict]:
    geo = {"x": 176, "y": 124, "w": 96, "h": 50}
    return [
        {"id": _id(), "name": "Badge", "type": "rect", **geo, "fill": fill, "radius": 6, "stroke": "#000000",
         "stroke_width": 0, "rotation": 0, "opacity": 1, "visible": True},
        {"id": _id(), "name": "Label", "type": "text", **geo, "text": text, "font": "inter", "font_weight": 900,
         "font_size": 30, "letter_spacing": 40, "color": color, "align": "center", "uppercase": True, "fit": True,
         "padding": 12, "rotation": 0, "opacity": 1, "visible": True},
    ]


def tag(text: str, fill: str, color: str) -> list[dict]:
    geo = {"x": 36, "y": 124, "w": 128, "h": 50}
    return [
        {"id": _id(), "name": "Tag", "type": "rect", **geo, "fill": fill, "radius": 4, "stroke": "#000000",
         "stroke_width": 0, "rotation": 0, "opacity": 1, "visible": True},
        {"id": _id(), "name": "Label", "type": "text", **geo, "text": text, "font": "inter", "font_weight": 900,
         "font_size": 28, "letter_spacing": 180, "color": color, "align": "center", "uppercase": True, "fit": True,
         "padding": 16, "rotation": 0, "opacity": 1, "visible": True},
    ]


def C(field, op, value="", value2=""):
    return {"field": field, "op": op, "value": value, "value2": value2}


def ov(name, slot, applies, conds, layers, match="all", enabled=True, sample=None):
    return {"id": _id(), "name": name, "enabled": enabled, "slot": slot, "applies": applies,
            "match": match, "conditions": conds, "layers": layers, "sample": sample or {}}


def default_overlays() -> list[dict]:
    """Order is priority: within a slot the first match wins."""
    return copy.deepcopy([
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
        # ---- corner ribbon ----------------------------------------------------
        ov("Series finale", "Corner", "series",
           [C("sonarr.finale_ago", "lte", 7), C("sonarr.aired_finale_type", "eq", "series")], ribbon("Series finale", INK, BONE)),
        ov("Season finale", "Corner", "series",
           [C("sonarr.finale_ago", "lte", 7), C("sonarr.aired_finale_type", "eq", "season")], ribbon("Season finale", RED, BONE)),
        ov("New series", "Corner", "series",
           [C("sonarr.premiered_ago", "lte", 21), C("sonarr.premiered_season", "eq", 1)], ribbon("New series", TEAL, BONE)),
        ov("New season", "Corner", "series",
           [C("sonarr.premiered_ago", "lte", 21), C("sonarr.premiered_season", "gt", 1)], ribbon("New season", AMBER)),
        ov("Just added", "Corner", "movie", [C("radarr.added_ago", "lte", 7), C("radarr.downloaded", "true")],
           ribbon("Just added", AMBER)),
        # ---- top pill ---------------------------------------------------------
        ov("Trending on the server", "Top", "both", [C("tracearr.rank", "lte", 10), C("tracearr.viewers", "gte", 2)],
           pill("#{tracearr.rank} on the server", PLUM, BONE)),
        ov("People watched", "Top", "both", [C("tracearr.viewers", "gte", 3)],
           pill("{tracearr.viewers} {tracearr.viewers|plural:person:people} watched this", INK, BONE, w=560)),
        ov("Trending on TMDB", "Top", "both", [C("tmdb.trending_rank", "lte", 20)],
           pill("Trending this week", BONE, INK)),
        ov("New episode", "Top", "series", [C("sonarr.episode_ago", "lte", 7)], pill("New episode", BONE, INK)),
        ov("Returning", "Top", "series", [C("sonarr.premiere_in", "between", 31, 365)],
           pill("Season {sonarr.premiere_season} · {sonarr.premiere_in|month}", INK, BONE)),
        ov("Ended", "Top", "series", [C("sonarr.status", "eq", "ended")],
           pill("Ended", "#2A2826", "#B9B2A6", w=200), enabled=False),
        # ---- small tag, top left ---------------------------------------------
        ov("New on Silo", "Tag", "both", [C("silo.added_ago", "lte", 7)], tag("New", AMBER, INK)),
        ov("Recently released", "Tag", "both", [C("silo.released_ago", "lte", 60)], tag("Fresh", BONE, INK), enabled=False),
        # ---- small badge ------------------------------------------------------
        ov("4K tag", "Badge", "both", [C("radarr.tags", "contains", "4k"), C("sonarr.tags", "contains", "4k")],
           badge("4K", BONE, INK), match="any"),
    ])


