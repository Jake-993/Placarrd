"""Run the same templating and rule cases through Python and the editor's JS; diff the results."""
import json, re, subprocess, sys
from datetime import date
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.sources import TYPES
from app.templating import fill, check, in_season, normalise_active
import tests.test_core as tc

fills = [(t, f) for t, f, _ in tc.test_fill.pytestmark[0].args[1]]
checks = [(c, f) for c, f, _ in tc.test_check.pytestmark[0].args[1]]
# extra fuzz-ish cases
import itertools, random
random.seed(1)
vals = [None, 0, 1, 2, 3.5, -1, "", "abc", "4K", ["4k", "kids"], [], True, False, "12"]
ops = ["lte", "gte", "lt", "gt", "eq", "ne", "between", "contains", "not_contains", "one_of", "exists", "missing", "true", "false"]
for _ in range(600):
    checks.append(({"field": "a", "op": random.choice(ops), "value": random.choice(["", "2", "4k", "season, 4k", "abc", "0"]),
                    "value2": random.choice(["", "5", "x"])}, {"a": random.choice(vals)} if random.random() > .1 else {}))
for _ in range(300):
    key = random.choice(list(TYPES))
    fmt = random.choice(["", "|when", "|recent", "|date", "|month", "|plural:person:people", "|ordinal", "|default:none", "|join:/", "|weekday"])
    fills.append((f"x {{{key}{fmt}}} y", {key: random.choice(vals)} if random.random() > .2 else {}))

# active dates: every day of a leap and a plain year against a spread of ranges, plus odd input
from datetime import timedelta
ends = ["01-01", "02-14", "02-29", "03-31", "06-21", "10-31", "12-01", "12-26", "12-31", "easter", "easter-2", "easter+1", "easter-47"]
wins = [{"from": a, "to": b} for a in ends for b in ends[::3]] + [None, {}, {"from": "13-01", "to": "12-01"}, {"from": "1-5", "to": " Easter + 1 "},
                                                               {"from": "02-30", "to": "03-01"}, {"from": "12-01"}, "12-01"]
days = [date(2027, 1, 1) + timedelta(days=i) for i in range(0, 365, 3)] + [date(2028, 2, 29), date(2028, 4, 14), date(2028, 4, 17)]
seasons = [(w, d) for w in wins for d in days]

today = date.today()
py = {"fill": [fill(t, f, TYPES, today) for t, f in fills], "check": [check(c, f) for c, f in checks],
      "season": [in_season(w, d) for w, d in seasons]}

src = (ROOT / "app/static/app.js").read_text()
part = src[src.index("/* ------------------------------------------------------------- templating"):src.index("/* fields this overlay refers to")]
js = f"""
const S = {{ meta: {{ types: {json.dumps(TYPES)} }} }};
{part}
const fills = {json.dumps(fills)}, checks = {json.dumps(checks)};
const seasons = {json.dumps([(w, [d.year, d.month, d.day]) for w, d in seasons])};
console.log(JSON.stringify({{ fill: fills.map(([t, f]) => fill(t, f)), check: checks.map(([c, f]) => check(c, f)),
  season: seasons.map(([w, d]) => inSeason(w, d)) }}));
"""
out = json.loads(subprocess.run(["node", "-"], input=js, capture_output=True, text=True, check=True).stdout)
bad = 0
for kind in ("fill", "check", "season"):
    cases = {"fill": fills, "check": checks, "season": [(w, str(d)) for w, d in seasons]}[kind]
    for i, (a, b) in enumerate(zip(py[kind], out[kind])):
        if a != b:
            bad += 1
            if bad <= 15:
                print(kind, json.dumps(cases[i]), "python:", repr(a), "js:", repr(b))
print(f"{len(fills)} templates, {len(checks)} conditions, {len(seasons)} season days, {bad} differences")
sys.exit(1 if bad else 0)
