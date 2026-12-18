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


def matches(overlay: dict, fields: dict, kind: str) -> bool:
    applies = overlay.get("applies", "both")
    if applies != "both" and applies != kind:
        return False
    conds = [c for c in overlay.get("conditions", []) if c.get("field")]
    if not conds:
        return False
    results = [check(c, fields) for c in conds]
    return all(results) if overlay.get("match", "all") == "all" else any(results)


def paired(a: dict, b: dict) -> bool:
    """Whether two overlays are set to show together, even in the same slot."""
    return b.get("id") in (a.get("show_with") or []) or a.get("id") in (b.get("show_with") or [])


def choose(overlays: list[dict], fields: dict, kind: str) -> list[dict]:
    """One overlay per slot: the first matching one in list order, plus any later
    matches in that slot that are set to show with every one already picked there."""
    taken: dict[str, list[dict]] = {}
    out = []
    for ov in overlays:
        if not ov.get("enabled", True):
            continue
        slot = (ov.get("slot") or "Main").strip().lower()
        there = taken.get(slot, [])
        if there and not all(paired(ov, o) for o in there):
            continue
        if matches(ov, fields, kind):
            taken.setdefault(slot, []).append(ov)
            out.append(ov)
    return out
