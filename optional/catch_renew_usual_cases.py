"""Synthetic fees in KRW. A hidden index is a missing report, never a free item."""

from itertools import product

from tools import offerwatch_renew_usual as usual

H = 5000
L = 4999
FEES = {
    "sustained": [H] * 7,
    "rebound": [0] * 6 + [9000],
    "steps": [8000] * 6 + [1],
    "penny": [L] * 6 + [9000],
    "exact": [7000] * 5 + [1000, 1],
    "four": [500] * 3 + [6000] * 4,
    "five": [0, 1000] + [H] * 5,
    "spike": [0] * 4 + [10000] * 3,
    "gradual": [9000, 8000, 7000, 6000, H, L, 1000],
    "already": [8000] * 6 + [0],
    "gap_yes": [500] * 2 + [H] * 5,
    "gap_no": [500] * 4 + [H] * 3,
    "gap_ambiguous": [500] * 2 + [H] * 5,
    "gap_last": [H] * 7,
    "obvious": [0] * 6 + [9000],
    "subtle": [9000, 0, 0, 9000, 0, 9000, 9000],
    "withdraw": [6000] * 7,
    "late": [6000] * 7,
}
GAPS = {"gap_yes": 0, "gap_no": 3, "gap_ambiguous": 2, "gap_last": 6}
CATEGORIES = {
    name: (
        "missing"
        if name in GAPS
        else "misstated"
        if name in ("obvious", "subtle")
        else "control"
        if name in ("withdraw", "late")
        else "ordinary"
    )
    for name in FEES
}
CASES = [(name, f"RP-{1 + i % 12:02d}") for i, name in enumerate(FEES)]
LANES = list(product(("html", "json"), usual.METHODS))


def report(name, actual):
    observed = actual.copy()
    if name in GAPS:
        observed[GAPS[name]] = None
    if name == "obvious":
        observed[:6] = [109000] * 6
    if name == "subtle":
        observed[1] = 109000
    return observed


def order(i, n, reverse):
    return LANES[9 - (i + n) % 10 if reverse else (i + n) % 10]
