"""Changelog fragments → CHANGELOG.md.

  python scripts/changelog.py                 print the next release's notes
  python scripts/changelog.py release 1.1.0   fold the fragments into CHANGELOG.md as ## 1.1.0
  python scripts/changelog.py check           fail if a fragment is malformed (for CI)
"""
from __future__ import annotations

import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOG = ROOT / "CHANGELOG.md"
FRAGS = ROOT / "changelog.d"
KINDS = ["Added", "Changed", "Fixed", "Removed"]


def parse(text: str, where: str) -> dict[str, list[str]]:
    """'### Added' headings with '- ' bullets (continuation lines indented) → {kind: [entry, ...]}."""
    out: dict[str, list[str]] = {k: [] for k in KINDS}
    kind = None
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        m = re.match(r"###\s+(\w+)\s*$", line)
        if m:
            if m[1] not in KINDS:
                raise ValueError(f"{where}:{n}: heading must be one of {', '.join(KINDS)}, not {m[1]!r}")
            kind = m[1]
        elif line.startswith("- "):
            if not kind:
                raise ValueError(f"{where}:{n}: an entry needs a ### heading above it")
            out[kind].append(line)
        elif line.startswith("  ") and kind and out[kind]:
            out[kind][-1] += "\n" + line
        else:
            raise ValueError(f"{where}:{n}: expected '### Heading', '- entry' or an indented continuation")
    return out


def fragments() -> list[Path]:
    return sorted(p for p in FRAGS.glob("*.md") if p.name.lower() != "readme.md")


def unreleased(log: str) -> tuple[str, int, int]:
    """The Unreleased section's body and where it sits in the file."""
    m = re.search(r"^## Unreleased[^\n]*\n", log, re.M)
    if not m:
        return "", -1, -1
    nxt = re.search(r"^## ", log[m.end():], re.M)
    end = m.end() + (nxt.start() if nxt else len(log) - m.end())
    return log[m.end():end], m.start(), end


def collect() -> dict[str, list[str]]:
    log = LOG.read_text()
    body, _, _ = unreleased(log)
    merged = parse(body, "CHANGELOG.md (Unreleased)")
    for f in fragments():
        for k, v in parse(f.read_text(), f.name).items():
            merged[k] = v + merged[k]  # fragments are newer than lines already in the file
    return merged


def render(entries: dict[str, list[str]]) -> str:
    return "\n".join(f"### {k}\n" + "\n".join(v) + "\n" for k, v in entries.items() if v)


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else "preview"
    if cmd == "check":
        for f in fragments():
            parse(f.read_text(), f.name)
        print(f"{len(fragments())} fragment(s) OK")
        return 0
    entries = collect()
    if cmd == "preview":
        print(render(entries) or "Nothing yet.")
        return 0
    if cmd == "release" and len(argv) == 2:
        ver = argv[1].lstrip("v")
        log = LOG.read_text()
        _, start, end = unreleased(log)
        section = f"## Unreleased\n\n## {ver} ({date.today().isoformat()})\n\n{render(entries)}\n"
        log = log[:start] + section + log[end:] if start >= 0 else log.rstrip() + "\n\n" + section
        LOG.write_text(log)
        for f in fragments():
            f.unlink()
        print(f"CHANGELOG.md now has ## {ver}; fragments removed.")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
