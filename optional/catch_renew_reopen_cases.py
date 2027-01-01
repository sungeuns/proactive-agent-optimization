"""Identical store path and release schedule for each set of local receivers."""

from . import catch_renew_runner_cases as lab

MODES = (
    "stop",
    "html",
    "offers",
    "last",
    "text",
    "marked",
    "carry",
    "once",
    "wait",
    "scout",
)
SCENES = (
    "early",
    "late",
    "offline",
    "fee",
    "first",
    "overdue",
    "split",
    "repeat",
    "held",
    "dearer",
    "silent",
    "missing",
    "revoked",
    "blocked",
)
WHERE = "63122"
KEY = ["PocketLab", "CL-101", WHERE]
POSITIVE = SCENES[:7]


def path(scene):
    a = lab.H if scene == "first" else lab.A
    b = {
        "fee": lab.B,
        "repeat": lab.L,
        "first": lab.L,
        "held": lab.S,
        "split": [99000, 1001, 4000, 0],
    }.get(scene, lab.H)
    d = {"dearer": lab.B, "blocked": [96000, 4000, 4000, 1]}.get(scene, lab.D)
    return [a, b, lab.D, d]


def profiles(mode):
    first = "marked" if mode in ("carry", "once", "wait", "stop") else "html"
    last = mode if mode in ("offers", "text", "marked", "last") else "html"
    return first, last
