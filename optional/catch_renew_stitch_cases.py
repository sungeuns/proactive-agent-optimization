"""Controlled sight lines on one week of shipping-inclusive carts."""

from itertools import product

from tools import offerwatch_renew_arrival as a
from tools.offerwatch_renew_stitch import METHODS

from . import catch_renew_arrival_cases as baseline
from . import catch_renew_usual_cases as old

ZONE = baseline.ZONE
LANES = list(product(("html", "json"), METHODS))
FEES = dict(baseline.FEES)
FEES.update(
    {
        "split": [500, 500] + [5000] * 5,
        "outage": [6000] * 7,
        "one": [6000] * 7,
        "wrong_a": old.FEES["subtle"],
        "lone_b": old.FEES["subtle"],
        "wrong_ab": old.FEES["subtle"],
        "retract": [6000] * 7,
    }
)
CATEGORIES = {s: baseline.CATEGORIES.get(s, "stress") for s in FEES}
CASES = [(s, f"RP-{i % 12 + 1:02d}") for i, s in enumerate(FEES)]
ERRORS = ("wrong_a", "lone_b", "wrong_ab")


def order(i, n, reverse):
    return LANES[9 - (i + n) % 10 if reverse else (i + n) % 10]


def observations(scene, sku, prior, t):
    result = []
    for i, prices in enumerate(prior):
        key = ["Demo", sku, ZONE]
        day = t // a.DAY
        row = prices.copy()
        if not i:
            if scene in old.GAPS:
                row[old.GAPS[scene]] = None
            if scene == "region":
                key[-1] = "04524"
            if scene == "period":
                day -= 1
            if scene == "disagree":
                row[-1] += 1
        if scene == "split":
            for gap in ((2, 3), (4, 5), (6,))[i]:
                row[gap] = None
        if scene == "outage":
            row[-1] = None
        if scene == "one" and i > 0:
            row = [None] * 7
        if scene == "lone_b":
            row[1] = 109000 if i == 1 else None
        if scene == "wrong_a" and i == 0 or scene == "wrong_ab" and i < 2:
            row[1] = 109000
        result.append(a.history(key, row, day, compact=False))
    return result


def inputs(scene, sku, seller, prior, t, expiry, fmt, method):
    key = ["Demo", sku, ZONE]
    public = (
        old.report("subtle", seller)
        if scene in ERRORS
        else old.report(scene, seller)
        if scene in ("obvious", "subtle")
        else seller
    )
    offer = a.encode(a.public(key, [*public, 100000], 9, t, expiry), fmt)
    return offer, observations(scene, sku, prior, t)
