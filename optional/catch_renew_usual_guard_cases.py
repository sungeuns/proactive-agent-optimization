"""Compare checking fixed dates with consulting seller-selected private observations."""

from itertools import product

from tools import offerwatch_renew_usual_dates as dates

from . import catch_renew_usual_cases as prior

METHODS = ("third", "recent4", "hint4", "recent5", "hint5")
LANES = list(product(("html", "json"), METHODS))
CASES = [prior.CASES[i] for i in (1, 4, 6, 8, 14, 15, 16, 17)]
FEES = prior.FEES
CATEGORIES = prior.CATEGORIES
report = prior.report


def order(i, n, reverse):
    return LANES[9 - (i + n) % 10 if reverse else (i + n) % 10]


def marker(method, past):
    return bytes([dates.suggest(past)]) if method.startswith("hint") else b""


def corroborate(method, extra, probes, previous, current):
    if method == "third":
        return {"verified": True, "read": []}
    if previous != probes[-1]:
        return {"verified": False, "read": []}
    bits = extra[0] if extra else 124
    return dates.verify(
        bits, probes[-1], current + 5000, probes.__getitem__, int(method[-1])
    )
