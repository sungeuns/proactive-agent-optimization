"""A week of current-only offers. Only the synthetic lab knows the future."""

from datetime import date, timedelta
from itertools import product

from tools import offerwatch_renew_daybook_agent as agent

from . import catch_renew_usual_cases as old

SKUS = [f"RP-{i:02d}" for i in range(1, 13)]
ZONE = "63122"
H, L = 5000, 0
VALUES = {
    "sustained": old.FEES["sustained"],
    "four": old.FEES["four"],
    "steps": old.FEES["steps"],
    "already": [H] * 6 + [L],
    "rebound": old.FEES["rebound"],
    "exact": old.FEES["exact"],
    "five": old.FEES["five"],
    "gradual": old.FEES["gradual"],
    "fake_week": [H, H, L, H, L, L, H],
    "last": [H] * 7,
    "genuine_gap": [H] * 7,
    "shipping": [0] * 7,
}
GAPS = {
    "sustained": [2],
    "steps": [1],
    "already": [6],
    "exact": [1],
    "five": [4],
    "gradual": [4],
    "fake_week": [4],
    "last": [6],
    "genuine_gap": [0, 1],
}
CASES = list(zip(VALUES, SKUS, strict=True)) + [
    ("withdraw", SKUS[0]),
    ("late", SKUS[0]),
]
METHODS = ("one", "all", "page", "gaps", "carry")
LANES = list(product(("html", "json"), METHODS))
CATEGORIES = {k: "normal" for k in VALUES}
CATEGORIES.update(shipping="shipping", withdraw="control", late="control")


def order(i, n, rep):
    return LANES[9 - (i + n) % 10 if rep else (i + n) % 10]


def prices(j):
    return {
        sku: 96000 + (fees[j] if j < 7 else 0)
        for sku, fees in zip(SKUS, VALUES.values(), strict=True)
    }


def csv(panels, method, today):
    need = agent.need
    need(method in METHODS and len(panels) == 8)
    collected = {k: [] for k in SKUS}
    for j, panel in enumerate(panels[:7]):
        if method == "one":
            rows = [o["doc"]["rows"][0] for o in panel["one"]]
        else:
            rows = panel["all"]["doc"]["rows"]
        for i, (scene, sku) in enumerate(zip(VALUES, SKUS, strict=True)):
            key, price, delivery, stock = rows[i]
            need(key == sku and stock == 1)
            empty = (method == "page" and i >= 6) or (
                method in ("gaps", "carry") and j in GAPS.get(scene, ())
            )
            collected[sku].append(None if empty else price + delivery)
    out = [agent.book.HEADER]
    for sku, past in collected.items():
        if method == "carry":
            past = agent.book.carry(past)
        for j, total in enumerate(past):
            if total is not None:
                out.append(
                    f"{today - timedelta(days=7 - j)},Demo,{sku},{ZONE},{total},1"
                )
    return ("\n".join(out) + "\n").encode()


def inputs(panels, sku, t, expiry, fmt, method):
    today = date.fromordinal(date(1970, 1, 1).toordinal() + t // agent.a.DAY)
    table = csv(panels, method, today)
    archive = agent.prior(table, sku, today)
    name, price, fee, stock = panels[-1]["all"]["doc"]["rows"][SKUS.index(sku)]
    agent.need(name == sku)
    sale = agent.encode(["Demo", sku, ZONE, 9, t, expiry, stock, price + fee], fmt)
    return table, sale, archive
