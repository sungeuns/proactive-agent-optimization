"""Separate the cost of a fresh price from evidence of an earlier price change."""

from . import catch_renew_wave_cases as plan

METHODS = ("now", "previous", "bit", "archive", "compact", "stale")
PROFILES = ("base", "mixed")


def matrix(rep):
    return [(p, f, m) for p in PROFILES for f in ("html", "json") for m in METHODS][
        :: -1 if rep else 1
    ]


def prefs(profile, i, k):
    if profile == "base":
        return 1, plan.PRICES[k] + 4000
    return (4 if i % 3 == 2 else 1), plan.PRICES[k] + 4000 + (0, 500, 1000, -1, 0)[
        i % 5
    ]
