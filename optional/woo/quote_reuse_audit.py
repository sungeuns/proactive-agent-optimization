"""Independent price/eligibility replay and HTTP byte accounting, offline only."""

import json
from itertools import product

from .quote_reuse import ARMS, BYTES, PROFILES, STEPS

BASE = ("product", "cart", "batch")
VERSIONS = {
    "database": "11.8.6",
    "db_schema": "11.4.1",
    "php": "8.5.4",
    "timezone": "Asia/Seoul",
    "woocommerce": "11.4.1",
    "wordpress": "7.2",
}
# Component totals of each recorded trial, excluding the common onboarding step.
EXPECTED = {
    False: {
        "fresh": (165, 54966, 66852, 129966, 384967),
        "read": (57, 42465, 0, 56658, 156269),
        "repair": (70, 52592, 221, 69611, 191916),
    },
    True: {
        "fresh": (165, 54966, 70524, 129966, 274232),
        "read": (57, 44403, 0, 56658, 89828),
        "repair": (70, 54972, 221, 69611, 112666),
    },
}


def check(value):
    if not value:
        raise ValueError("Unexpected anonymous quote evidence")


def equal(a, b):
    check(json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True))


def inspect(data, guests):
    check(set(data) == {"versions", "guests", "orders", "rows"})
    equal(data["versions"], VERSIONS)
    equal([data["guests"], data["orders"]], [guests, 0])


def calls(trace, routes, *, reject=False):
    check(len(trace) == len(routes))
    for c, route in zip(trace, routes, strict=True):
        check(set(c) == {"route", "status", *BYTES})
        check(c["route"] == route)
        status = (
            207 if route == "batch" else 400 if route == BASE_RETRY and reject else 200
        )
        equal(c["status"], status)
        check(all(type(c[k]) is int and 0 <= c[k] < 1 << 20 for k in BYTES))
        check(all(c[k] > 0 for k in BYTES if k != "request_body"))
        check((c["request_body"] > 0) == (route in ("batch", BASE_RETRY)))


BASE_RETRY = "cart/apply-coupon"


def quote(step, profile):
    no_match = profile != "matched" and step in ("restrict", "still")
    if step == "stockout":
        return {"status": "no_stock"}
    if step in ("raise", "spent", "expire") or no_match:
        return {"status": "unavailable"}
    price = {"up": 110001, "edge": 110000}.get(step, 100000)
    discount = 15000 if STEPS.index(step) >= STEPS.index("more") else 10000
    basis = price if profile == "other" or step == "before" else price - discount
    fee = 8000 if STEPS.index(step) >= STEPS.index("fee") else 15000
    shipping = 0 if basis >= 100000 else fee
    return {
        "status": "ready",
        "discount": discount,
        "shipping": shipping,
        "total": price - discount + shipping,
    }


def expected(step, profile, arm):
    ref = quote(step, profile)
    if step == "start" or arm == "fresh":
        return ref, ("product",) if step == "stockout" else BASE
    get = ("cart",)
    if step == "stockout":
        return {
            "status": "error",
            "total": quote("more", profile)["total"],
            "coupon": True,
        }, get
    if arm == "read" and STEPS.index(step) > STEPS.index("raise"):
        return {"status": "missing", "total": 100000}, get
    if arm == "repair" and (
        step in ("lower", "return", "renew")
        or (profile != "matched" and step in ("still", "open"))
    ):
        return ref, (*get, BASE_RETRY)
    if ref["status"] == "unavailable":
        return {"status": "error", "total": 100000, "coupon": False}, get
    return ref, get


def counts(trace):
    return (len(trace), *[sum(c[k] for c in trace) for k in BYTES])


def outcome(q, total_only=False):
    return (total_only or q["status"] == "ready") and 0 < q.get("total", 0) <= 100000


def score(rows, arm, *, total_only=False):
    tp = fp = fn = wrong_total = 0
    for row in rows:
        ref = row["arms"]["fresh"]["quote"]
        value = row["arms"][arm]["quote"]
        actual = outcome(value, total_only)
        allowed = outcome(ref)
        tp += actual and allowed
        fp += actual and not allowed
        fn += allowed and not actual
        wrong_total += actual and allowed and ref["total"] != value["total"]
    return {"hits": tp, "false": fp, "missed": fn, "wrong_total": wrong_total}


def audit(data, compact=False):
    inspect(data, 63)
    rows = data["rows"]
    for row, (step, profile) in zip(rows, product(STEPS, PROFILES), strict=True):
        check(set(row) == {"step", "profile", "arms"})
        check((row["step"], row["profile"]) == (step, profile))
        check(set(row["arms"]) == set(ARMS))
        for name, arm in row["arms"].items():
            check(set(arm) == {"quote", "calls"})
            ref, routes = expected(step, profile, name)
            equal(arm["quote"], ref)
            calls(arm["calls"], routes, reject=ref["status"] == "unavailable")
    initial = (9, 3006, 3918, 7119, 16194) if compact else (9, 3006, 3714, 7119, 23187)
    n = len(PROFILES)
    summary = {"initial": initial}
    for name in ARMS:
        check(
            counts([c for r in rows[:n] for c in r["arms"][name]["calls"]]) == initial
        )
        observed = counts([c for r in rows[n:] for c in r["arms"][name]["calls"]])
        check(observed == EXPECTED[compact][name])
        summary[name] = {
            "components": observed,
            "bytes": sum(observed[1:]),
            **score(rows[n:], name),
        }
    summary["total_only"] = score(rows[n:], "read", total_only=True)
    return summary


def audit_lifetime(data):
    inspect(data, 4)
    plan = [
        ("start", "refresh"),
        ("start", "original"),
        ("start", "sleep"),
        ("middle", "refresh"),
        ("middle", "original"),
        ("later", "refresh"),
        ("later", "original"),
        ("later", "sleep"),
        ("idle", "refresh"),
        ("idle", "fresh"),
    ]
    blank = 0
    for row, (stage, arm) in zip(data["rows"], plan, strict=True):
        check(set(row) == {"stage", "arm", "calls", "quote"})
        check((row["stage"], row["arm"]) == (stage, arm))
        setup = stage == "start" or arm == "fresh"
        empty = (stage == "later" and arm != "refresh") or (
            stage == "idle" and arm == "refresh"
        )
        blank += empty
        equal(row["quote"], {"status": "empty"} if empty else quote("start", "matched"))
        calls(row["calls"], BASE if setup else ("cart",))
    numbers = counts([c for row in data["rows"] for c in row["calls"]])
    check(numbers == (18, 8478, 4984, 15267, 41592))
    return {"components": numbers, "empty_200": blank}
