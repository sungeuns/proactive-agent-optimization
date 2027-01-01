"""Registered cases and local projection common to capture and independent replay."""

from itertools import product

from .catch_renew_pool_http import FORMATS, SKU

METHODS = ("rotate", "batch", "full", "changes", "journal")
LANES = list(product(FORMATS, METHODS))
TESTS = [("normal", sku) for sku in SKU] + list(
    zip(
        ["gap"] * 4 + ["delay"] * 2 + ["late", "outage", "flat", "withdraw", "fee"],
        SKU[1:],
        strict=True,
    )
)
CUT = {"gap": 250, "delay": 1700, "late": 3100, "outage": 5000}
LOW = 100000
HIGH = 105000
MS = 10**6


def order(i, n, rep):
    idx = (i + n) % len(LANES)
    return LANES[9 - idx if rep else idx]


def watches(join, withdrawn=None):
    return [
        {
            "id": sku,
            "sku": sku,
            "cap": LOW,
            "since": join // MS,
            "end": join // MS + 30_000,
        }
        for sku in SKU
        if sku != withdrawn
    ]


def evidence(sku, track):
    """These are device observation times, never backdate a late observation."""
    before, now = track[2], track[3]
    index = SKU.index(sku)
    rows = []
    for revision, (at, snapshot), end in [
        (2, before, now[0]),
        (3, now, now[1]["products"][index]["until"]),
    ]:
        p = snapshot["products"][index]
        if p["sku"] != sku or not p["available"]:
            raise ValueError("Unexpected public item")
        rows.append(
            ["Demo", sku, "63122", revision, at, 96000, p["price"] - 96000, 1, end]
        )
    return rows
