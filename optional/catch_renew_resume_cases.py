"""Fixed simultaneous watches with different times of enrollment."""

from . import catch_renew_wave_cases as plan

METHODS = ("now", "baseline", "previous", "skip", "history", "continuous")


def matrix(rep):
    return [(j, fmt, m) for j in (1, 4) for fmt in ("html", "json") for m in METHODS][
        :: -1 if rep else 1
    ]


def settings(r, duration):
    s = plan.settings("plain", duration)
    if r == 2:
        s["prices"] = {
            k: min(p + 1000, 97000) if k != "OW-F" and (i % 4 != 3 or i == 63) else p
            for i, (k, p) in enumerate(plan.PRICES.items())
        }
    if r == 3:
        s["reserve"] = "OW-C"
    if r == 5:
        s["extra"] = "OW-F"
    return s
