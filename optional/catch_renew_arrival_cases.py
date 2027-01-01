"""Controlled archive conditions for first-day watches."""

from itertools import product

from tools import offerwatch_renew_arrival as a
from tools.offerwatch_renew_arrival_agent import PENDING

from . import catch_renew_usual_cases as old

METHODS = ("none", "copy", "five", "full", "bounds")
LANES = list(product(("html", "json"), METHODS))
FEES = {
    key: old.FEES[key]
    for key in (
        "rebound",
        "sustained",
        "steps",
        "exact",
        "four",
        "five",
        "gradual",
        "already",
        "gap_yes",
        "gap_ambiguous",
        "gap_last",
        "obvious",
        "subtle",
    )
}
FEES.update(
    {name: [6000] * 7 for name in ("region", "period", "disagree", "withdraw", "late")}
)
CATEGORIES = {m: old.CATEGORIES.get(m, "source") for m in FEES}
CASES = [(scene, f"RP-{i % 12 + 1:02d}") for i, scene in enumerate(FEES)]
ZONE = "63122"


def order(i, n, reverse):
    return LANES[9 - (i + n) % 10 if reverse else (i + n) % 10]


def inputs(scene, sku, seller, prior, t, expiry, fmt, method):
    key = ["Demo", sku, ZONE]
    public = old.report(scene, seller) if scene in ("obvious", "subtle") else seller
    offer = a.encode(a.public(key, [*public, 100000], 9, t, expiry), fmt)
    if method == "none":
        return offer, PENDING
    day = t // a.DAY
    records = prior.copy()
    if method == "copy":
        records = public.copy()
    else:
        if scene in old.GAPS:
            records[old.GAPS[scene]] = None
        if scene == "region":
            key[-1] = "04524"
        if scene == "disagree":
            records[-1] += 1
        if scene == "period":
            day -= 1
        if method == "five":
            records[:2] = [None, None]
    return offer, a.history(key, records, day, compact=method in ("copy", "bounds"))
