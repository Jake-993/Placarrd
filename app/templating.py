"""Text templates and rule conditions.

Templates: {field} or {field|formatter} or {field|formatter:arg:arg}
    {sonarr.premiere_in|when}      -> "in 5 days" / "tomorrow" / "today"
    {radarr.added_ago|recent}      -> "today" / "yesterday" / "this week" / "this month"
    {sonarr.premiere_in|date}      -> "WED 23 DEC"
    {tracearr.viewers} {tracearr.viewers|plural:person:people}
    {tracearr.rank|ordinal}        -> "3rd"
    {radarr.studio|default:Unknown}
Day fields come in two kinds: *_in (days from now) and *_ago (days back);
the date formatters use the field type to know which way to count.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

TOKEN = re.compile(r"\{([a-z0-9_.]+)((?:\|[^}|]*)*)\}")
MONTHS = ["JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE", "JULY", "AUGUST",
          "SEPTEMBER", "OCTOBER", "NOVEMBER", "DECEMBER"]
DAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]


def _as_num(v):
    if isinstance(v, (bool, list, dict)):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _offset_date(v, kind: str, today: date) -> date | None:
    n = _as_num(v)
    if n is None:
        return None
    return today + timedelta(days=int(n) if kind != "days_ago" else -int(n))


def format_value(v, fmt: str, args: list[str], kind: str, today: date) -> str:
    if fmt == "default":
        return _plain(v) if v not in (None, "", []) else (args[0] if args else "")
    if v is None or v == "":
        return ""
    n = _as_num(v)
    if fmt == "when":
        if n is None:
            return ""
        n = int(n) if kind != "days_ago" else -int(n)
        if n == 0:
            return "today"
        if n == 1:
            return "tomorrow"
        if n == -1:
            return "yesterday"
        return f"in {n} days" if n > 0 else f"{-n} days ago"
    if fmt == "recent":  # today / yesterday / this week / this month, then a day count
        if n is None:
            return ""
        n = int(n) if kind != "days_ago" else -int(n)
        if n == 0:
            return "today"
        if abs(n) == 1:
            return "tomorrow" if n > 0 else "yesterday"
        if abs(n) <= 7:
            return "this week"
        if abs(n) <= 31:
            return "this month"
        return f"in {n} days" if n > 0 else f"{-n} days ago"
    if fmt in ("date", "date_long", "month", "weekday", "day"):
        d = _offset_date(v, kind, today)
        if not d:
            return ""
        return {"date": f"{DAYS[d.weekday()]} {d.day} {MONTHS[d.month - 1][:3]}",
                "date_long": f"{d.day} {MONTHS[d.month - 1]}",
                "month": f"{MONTHS[d.month - 1]} {d.year}",
                "weekday": DAYS[d.weekday()], "day": str(d.day)}[fmt]
    if fmt == "plural":
        one, many = (args + ["", "s"])[:2] if len(args) >= 2 else ("", args[0] if args else "s")
        return one if n == 1 else many
    if fmt == "ordinal" and n is not None:
        i = int(n)
        suf = "th" if 10 <= i % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(i % 10, "th")
        return f"{i}{suf}"
    if fmt == "pad" and n is not None:
        return str(int(n)).zfill(int(args[0]) if args else 2)
    if fmt == "join" and isinstance(v, list):
        return (args[0] if args else ", ").join(map(str, v))
    if fmt == "first" and isinstance(v, list):
        return str(v[0]) if v else ""
    return _plain(v)


def _plain(v) -> str:
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, list):
        return ", ".join(map(str, v))
    return str(v)


def fill(text: str, fields: dict, types: dict | None = None, today: date | None = None) -> str:
    types = types or {}
    today = today or date.today()

    def sub(m):
        key, chain = m.group(1), m.group(2)
        if key not in fields and key not in types:
            return m.group(0)  # not a field we know: leave it visible so typos get noticed
        v = fields.get(key)
        if not chain:
            return _plain(v) if v is not None else ""
        out = v
        for part in chain.split("|")[1:]:
            name, *args = part.split(":")
            out = format_value(out, name.strip(), args, types.get(key, ""), today)
        return out

    return TOKEN.sub(sub, text or "")


# ------------------------------------------------------------------ conditions
OPS = [
    ("lte", "is at most"), ("gte", "is at least"), ("lt", "is under"), ("gt", "is over"),
    ("eq", "is"), ("ne", "is not"), ("between", "is between"),
    ("contains", "contains"), ("not_contains", "doesn't contain"), ("one_of", "is one of"),
    ("exists", "has a value"), ("missing", "has no value"),
    ("true", "is yes"), ("false", "is no"),
]


def _norm(v):
    return _plain(v).strip().lower()


def check(cond: dict, fields: dict) -> bool:
    op = cond.get("op", "eq")
    v = fields.get(cond.get("field", ""))
    target = cond.get("value", "")
    if op == "exists":
        return v not in (None, "", [])
    if op == "missing":
        return v in (None, "", [])
    if op == "true":
        return v is True or _norm(v) in ("true", "yes", "1")
    if op == "false":
        return not (v is True or _norm(v) in ("true", "yes", "1"))
    if v is None or v == "":
        return op == "not_contains" or op == "ne"
    if op in ("contains", "not_contains"):
        hay = [_norm(x) for x in v] if isinstance(v, list) else [_norm(v)]
        needles = [_norm(x) for x in str(target).split(",") if x.strip()]
        hit = any(n in h if not isinstance(v, list) else n == h for n in needles for h in hay)
        return hit if op == "contains" else not hit
    if op == "one_of":
        opts = [_norm(x) for x in str(target).split(",")]
        vals = [_norm(x) for x in v] if isinstance(v, list) else [_norm(v)]
        return any(x in opts for x in vals)
    a, b = _as_num(v), _as_num(target)
    if op == "between":
        lo, hi = _as_num(target), _as_num(cond.get("value2"))
        return a is not None and lo is not None and hi is not None and lo <= a <= hi
    if a is not None and b is not None:
        return {"lte": a <= b, "gte": a >= b, "lt": a < b, "gt": a > b, "eq": a == b, "ne": a != b}.get(op, False)
    return {"eq": _norm(v) == _norm(target), "ne": _norm(v) != _norm(target)}.get(op, False)


# ------------------------------------------------------------------ active dates
# An overlay can be limited to part of the year: {"from": "12-01", "to": "12-31"} (month-day, both days
# included, every year). A range whose end comes before its start wraps the new year ("12-26" to "01-02").
# Either end can also be Easter, which moves each year: "easter", "easter-2" (Good Friday), "easter+1".
DAY_RE = re.compile(r"^\s*(?:(\d{1,2})-(\d{1,2})|easter\s*(?:([+-])\s*(\d{1,2}))?)\s*$", re.I)


def easter(year: int) -> date:
    """Western (Gregorian) Easter Sunday."""
    a, (b, c) = year % 19, divmod(year, 100)
    d, e = divmod(b, 4)
    g = (b - (b + 8) // 25 + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(year, month, day + 1)


def parse_day(text) -> str | None:
    """A cleaned-up range end ("12-01", "easter-2"), or None when it isn't one."""
    m = DAY_RE.match(str(text or ""))
    if not m:
        return None
    if m.group(1):
        mo, d = int(m.group(1)), int(m.group(2))
        if not 1 <= mo <= 12 or not 1 <= d <= (29 if mo == 2 else 30 if mo in (4, 6, 9, 11) else 31):
            return None
        return f"{mo:02d}-{d:02d}"
    n = int(m.group(4) or 0)
    if n > 60:
        return None
    return "easter" if not n else f"easter{m.group(3)}{n}"


def normalise_active(w) -> dict | None:
    """{"from", "to"} cleaned up, or None for always on. Raises ValueError for a range that can't be read."""
    if not w:
        return None
    if not isinstance(w, dict):
        raise ValueError("Active dates need a from and a to")
    a, b = parse_day(w.get("from")), parse_day(w.get("to"))
    if not a or not b:
        raise ValueError("Active dates are month-day, like 12-01, or easter, easter-2, easter+1")
    return {"from": a, "to": b}


def _md(day: str, year: int) -> tuple[int, int]:
    if day.startswith("easter"):
        d = easter(year) + timedelta(days=int(day[6:] or 0))
        return d.month, d.day
    mo, d = day.split("-")
    return int(mo), int(d)


def in_season(w, today: date | None = None) -> bool:
    """Whether today falls in an overlay's active dates (always true without any)."""
    try:
        w = normalise_active(w)
    except ValueError:
        return False
    if not w:
        return True
    today = today or date.today()
    t, a, b = (today.month, today.day), _md(w["from"], today.year), _md(w["to"], today.year)
    return a <= t <= b if a <= b else t >= a or t <= b


def matches(overlay: dict, fields: dict, kind: str, today: date | None = None) -> bool:
    applies = overlay.get("applies", "both")
    if applies != "both" and applies != kind:
        return False
    active = overlay.get("active")
    if active and not in_season(active, today):
        return False
    conds = [c for c in overlay.get("conditions", []) if c.get("field")]
    if not conds:
        return bool(active)  # dates alone are enough; with neither, a new blank overlay stays off
    results = [check(c, fields) for c in conds]
    return all(results) if overlay.get("match", "all") == "all" else any(results)


def paired(a: dict, b: dict) -> bool:
    """Whether two overlays are set to show together, even in the same slot."""
    return b.get("id") in (a.get("show_with") or []) or a.get("id") in (b.get("show_with") or [])


def choose(overlays: list[dict], fields: dict, kind: str, today: date | None = None) -> list[dict]:
    """One overlay per slot: the first matching one in list order, plus any later
    matches in that slot that are set to show with that first one."""
    taken: dict[str, list[dict]] = {}
    out = []
    for ov in overlays:
        if not ov.get("enabled", True):
            continue
        slot = (ov.get("slot") or "Main").strip().lower()
        there = taken.get(slot, [])
        if there and not paired(ov, there[0]):
            continue
        if matches(ov, fields, kind, today):
            taken.setdefault(slot, []).append(ov)
            out.append(ov)
    return out
