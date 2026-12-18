"""Quality read from the files themselves: resolution, HDR, Dolby Vision, Atmos, audio and codec.

Silo probes every file it scans and lists each one as a version of its title. A movie takes its
best version (highest resolution, then the richest HDR, then Atmos, then the most channels).
A show has no files of its own, so it takes what most of its episodes have, each episode
counting its best version. Episodes are only read when an overlay or collection for shows
uses one of these fields, because a big library can hold tens of thousands of them.
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict

from . import store

SERIES_FILE = "series_quality.json"

HDR = {"dolby_vision": ("Dolby Vision", "DV", 4), "hdr10_plus": ("HDR10+", "HDR10+", 3), "hdr10": ("HDR10", "HDR", 2),
       "hlg": ("HLG", "HLG", 1), "hdr_unknown": ("HDR", "HDR", 1)}
AUDIO = {"truehd": "TrueHD", "eac3": "DD+", "ac3": "DD", "dts": "DTS", "aac": "AAC", "flac": "FLAC", "opus": "Opus",
         "mp3": "MP3", "vorbis": "Vorbis", "alac": "ALAC"}
VIDEO = {"hevc": "HEVC", "h265": "HEVC", "h264": "H.264", "avc": "H.264", "av1": "AV1", "vp9": "VP9",
         "mpeg2video": "MPEG-2", "mpeg4": "MPEG-4", "vc1": "VC-1"}
CHANNELS = {1: "1.0", 2: "2.0", 3: "2.1", 6: "5.1", 7: "6.1", 8: "7.1"}

# every field this module sets; overlays or collections using one of these on shows make a run read episodes
KEYS = ("silo.resolution", "silo.quality", "silo.hdr", "silo.dolby_vision", "silo.atmos", "silo.audio",
        "silo.channels", "silo.video_codec", "silo.format", "silo.versions")


def _height(res) -> int | None:
    """'2160p', '4K', '1080i', 1080 -> a standard height. Odd crops (1920x800) snap to their class."""
    if res is None:
        return None
    s = str(res).strip().lower()
    if s in ("4k", "uhd"):
        return 2160
    if s in ("8k",):
        return 4320
    if s == "sd":
        return 480
    if "x" in s:  # 1920x800: a cropped 1080p file, so go by the wider of width and height
        w, _, h = s.partition("x")
        if w.strip().isdigit() and h.strip().isdigit():
            by_w = next((std for floor, std in ((5000, 4320), (3400, 2160), (2200, 1440), (1700, 1080), (1100, 720))
                         if int(w) >= floor), 480)
            return max(by_w, _height(h) or 0)
    digits = "".join(ch for ch in s if ch.isdigit())
    if not digits:
        return None
    h = int(digits)
    for floor, std in ((3000, 4320), (1800, 2160), (1300, 1440), (900, 1080), (650, 720), (540, 576)):
        if h >= floor:
            return std
    return 480


def _label(h: int) -> str:
    return {4320: "8K", 2160: "4K", 1440: "1440p", 1080: "1080p", 720: "720p"}.get(h, "SD")


def version_fields(v: dict) -> dict:
    """The fields one file gives."""
    out = {}
    h = _height(v.get("resolution"))
    if h:
        out["silo.resolution"] = h
        out["silo.quality"] = _label(h)
    hdr = HDR.get(str(v.get("dynamic_range") or "").lower())
    if hdr:
        out["silo.hdr"] = hdr[0]
    out["silo.dolby_vision"] = str(v.get("dynamic_range") or "").lower() == "dolby_vision"
    out["silo.atmos"] = bool(v.get("atmos"))
    codec = str(v.get("codec_audio") or "").lower()
    if codec:
        out["silo.audio"] = AUDIO.get(codec, "PCM" if codec.startswith("pcm") else codec.upper())
    ch = v.get("audio_channels")
    if isinstance(ch, int) and ch > 0:
        out["silo.channels"] = CHANNELS.get(ch, f"{ch}.0")
    vc = str(v.get("codec_video") or "").lower()
    if vc:
        out["silo.video_codec"] = VIDEO.get(vc, vc.upper())
    parts = [out.get("silo.quality")] if h else []
    if hdr:
        parts.append(hdr[1])
    if out["silo.atmos"]:
        parts.append("Atmos")
    if parts:
        out["silo.format"] = " ".join(parts)
    return out


def _rank(v: dict) -> tuple:
    hdr = HDR.get(str(v.get("dynamic_range") or "").lower())
    ch = v.get("audio_channels")
    return (_height(v.get("resolution")) or 0, hdr[2] if hdr else 0, bool(v.get("atmos")), ch if isinstance(ch, int) else 0)


def best(versions) -> dict | None:
    vs = [v for v in versions or [] if isinstance(v, dict)]
    return max(vs, key=_rank) if vs else None


def title_fields(versions) -> dict:
    """A movie's (or one episode's) fields: its best version, plus how many versions it has."""
    vs = [v for v in versions or [] if isinstance(v, dict)]
    top = best(vs)
    if not top:
        return {}
    return {**version_fields(top), "silo.versions": len(vs)}


def _common(per_episode: list[dict]) -> dict:
    """What most episodes have. A tie goes to the better value, so half 4K and half 1080p reads 4K."""
    out, n = {}, len(per_episode)
    for key in KEYS:
        if key == "silo.versions":
            continue
        vals = [f.get(key) for f in per_episode]
        if key in ("silo.dolby_vision", "silo.atmos"):
            out[key] = sum(1 for x in vals if x) * 2 >= n and any(vals)
            continue
        counts = Counter(json.dumps(x) for x in vals)
        pick = max(counts.items(), key=lambda kv: (kv[1], _order(key, json.loads(kv[0]))))[0]
        val = json.loads(pick)
        if val is not None:
            out[key] = val
    return out


def _order(key: str, val) -> tuple:
    if val is None:
        return (0, 0)
    if key == "silo.resolution":
        return (1, val)
    if key == "silo.hdr":
        return (1, next((r for name, _, r in HDR.values() if name == val), 0))
    return (1, 0)


def by_series(episodes: list[dict]) -> dict[str, dict]:
    """{series content_id: fields} from Silo's episode list."""
    groups = defaultdict(list)
    for ep in episodes:
        if not isinstance(ep, dict) or not ep.get("series_id"):
            continue
        f = title_fields(ep.get("versions"))
        if f:
            groups[str(ep["series_id"])].append(f)
    return {sid: _common(eps) for sid, eps in groups.items() if eps}


_SERIES: dict | None = None


def save_series(data: dict) -> None:
    global _SERIES
    _SERIES = data
    try:
        store._write(SERIES_FILE, data)
    except OSError:
        pass


def series_fields(content_id: str) -> dict:
    """A show's fields from the last run that read episodes (a webhook doesn't re-read them)."""
    global _SERIES
    if _SERIES is None:
        got = store._read(SERIES_FILE, {})
        _SERIES = got if isinstance(got, dict) else {}
    return dict(_SERIES.get(str(content_id)) or {})


def needs_episodes(cfg: dict) -> bool:
    """True when something that applies to shows uses a quality field."""
    used = [o for o in cfg.get("overlays") or [] if o.get("enabled", True) and o.get("applies", "both") != "movie"]
    cols = cfg.get("collections")
    blob = json.dumps([used, cols], default=str)
    return any(f'"{k}"' in blob or "{" + k in blob for k in KEYS)
