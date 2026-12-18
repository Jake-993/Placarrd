"""Placarrd's version, and what the running build was made from.

VERSION is bumped by hand when a release is cut (see RELEASING.md); the release workflow
refuses a v* tag that doesn't match it. The image build bakes in the commit and the channel,
so a :latest image built from main can tell how far behind main it is.
"""
from __future__ import annotations

import os

VERSION = "1.0.0"

REPO = os.environ.get("PLACARRD_REPO", "jake-993/placarrd")
COMMIT = os.environ.get("PLACARRD_COMMIT", "").strip()
BUILT = os.environ.get("PLACARRD_BUILT", "").strip()
# "release" for images built from a v* tag, "main" for :latest builds from the main branch,
# "dev" for anything run from a checkout
CHANNEL = os.environ.get("PLACARRD_CHANNEL", "").strip() or ("main" if COMMIT else "dev")


def info() -> dict:
    return {"version": VERSION, "commit": COMMIT, "short_commit": COMMIT[:7], "built": BUILT,
            "channel": CHANNEL, "repo": REPO}


def parse(v: str) -> tuple:
    """'v1.2.3' → (1, 2, 3, 1); a pre-release such as 1.2.3-beta.1 sorts before 1.2.3."""
    v = (v or "").strip().lstrip("vV")
    core, _, pre = v.partition("-")
    nums = []
    for part in core.split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        nums.append(int(digits) if digits else 0)
    while len(nums) < 3:
        nums.append(0)
    return (*nums[:3], 0 if pre else 1)


def newer(a: str, b: str) -> bool:
    """Is version a newer than version b?"""
    return parse(a) > parse(b)
