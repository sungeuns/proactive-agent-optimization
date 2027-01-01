"""Reconstruct single-product cap and coupon decisions from disposable Store API carts."""

import argparse
import json
from pathlib import Path

from .catch_renew_shelfstart_woo import OUT, VERSIONS, check, digest, same

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "results/measured/catch-renew-honour-woo.json"
PINS = {
    "optional/catch_renew_honour_woo_live.py": "c7e6b61e0aedf6becb7bd44b0405692fa98572504b0aa126ca9cfb2d433e7093",
    "optional/catch_renew_honour_woo.php": "57598665984fbe62c0f330c5623c349ccbdee1dfbabb6f95cf63759cffc3ed2a",
    "optional/catch_renew_honour_woo_run.sh": "cf2452120507a265d25ecdedfd90a96de10d69507e9eca99b0e48c4bd00cd256",
    "research/catch-renew-honour-woo-plan.ko.md": "dceff95251165aaad3827917c3fbb34cf10739b9ef6a690af3fcfe65d40340e4",
    "optional/woo/runtime.py": "42516db69d23da83839241bdc8bf87dd118f81436f5ac649769f1cc2c3cbb18c",
    "optional/woo/bootstrap.php": "eb4f069eff59f13156286da29f6911f8f727d8ac92c7a3b5dd91122f9755073a",
    "optional/woo/patch.php": "4d532843fbf3385ae7269f1042e90312ed60a79668e256b4432e523629b34898",
    "results/measured/catch-renew-honour-woo.json": "84d9beedff6dbd21581a86f62399cf25c4141533952f5786ea84d8dacc764e38",
}
ARMS = ("base", "fixed", "adjust", "cap")
INCREASE = ("one", "some", "full")
VALID = ("same", *INCREASE, "lower")
MISMATCH = ("over", "shipping", "fee", "stock", "zone", "sku", "qty")
SCENES = (*VALID, *MISMATCH)
REJECT = "woocommerce_rest_cart_coupon_error"


def read():
    for name, pin in PINS.items():
        check(digest((ROOT / name).read_bytes()) == pin, "changed experiment")
    return json.loads(PATH.read_bytes())


def expected(name, mode, end):
    price = {
        "same": 96000,
        "one": 96001,
        "some": 96350,
        "lower": 95500,
        "over": 97001,
        "at": 96000,
    }.get(name, 97000)
    qty = 1 + int(name == "qty")
    stock = 0 if name == "stock" else 2
    shipping = 4000 + int(name == "shipping")
    fee = int(name == "fee")
    sku = "OB" if name == "sku" else "OA"
    zone = "63122" if name == "zone" else "04524"
    status = 201 if stock else 400
    state = {"price": price, "shipping": shipping, "fee": fee, "stock": stock}
    request = {"sku": sku, "qty": qty, "zone": zone, "arm": mode}
    routes = [("", 200), ("/update-customer", 200), ("/add-item", status)]
    coupon = None
    reduction = 0
    if mode in ("fixed", "adjust") and stock:
        amount = 1000 if mode == "fixed" else max(0, min(1000, price - 96000))
        coupon = {"amount": amount, "expiry": end}
        if amount:
            accepted = sku == "OA" and name != "late"
            rc = 200 if accepted else 400
            routes.append(("/apply-coupon", rc))
            coupon["status"] = rc
            if accepted:
                reduction = amount
            else:
                coupon["error"] = REJECT
    enabled = mode == "cap" and name in INCREASE
    net = 96000 if enabled else price * qty
    amount = net + shipping + fee - reduction
    bill = (
        None
        if not stock
        else {
            "items": net,
            "shipping": shipping,
            "discount": reduction,
            "fees": fee,
            "tax": 0,
            "total": amount,
        }
    )
    row = (
        state
        | request
        | {
            "status": status,
            "error": None if stock else OUT,
            "coupon": coupon,
            "bill": bill,
        }
    )
    return state, row, routes, enabled


def verify_row(r, name, mode, start, end, state):
    lo, hi = r["started"], r["finished"]
    check(type(lo) is int and type(hi) is int and state["at"] <= lo < hi, "cart times")
    if name == "edge":
        check(end <= lo and hi < end + 1000, "expiry second")
    elif name == "late":
        check(lo >= end + 1000, "after expiry second")
    elif name in SCENES:
        check(start <= state["at"] <= lo and hi < end, "offer period")
    else:
        check(hi <= start, "prior period")
    fields, want, routes, enabled = expected(name, mode, end)
    same(state, fields | {"at": state["at"]}, "store observations")
    same(
        {
            k: v
            for k, v in r.items()
            if k not in ("started", "finished", "checks", "events")
        },
        want,
        "cart result",
    )
    same([[e[0], e[3]] for e in r["events"]], routes, "Store API sequence")
    last = lo
    for _, a, b, _ in r["events"]:
        check(type(a) is int and type(b) is int and last <= a <= b <= hi, "REST times")
        last = b
    if mode == "cap" and name != "stock":
        check(len(r["checks"]) == 1, "cart price check count")
        t, applied = r["checks"][0]
        _, a, b, _ = r["events"][2]
        check(type(t) is int and a <= t <= b and applied is enabled, "cap timing")
    else:
        same(r["checks"], [], "extra cap checks")


def audit(data):
    check(len(data) == 2, "installations")
    last = 0
    stats = {"carts": 0, "calls": 0, "rows": {}, "expiry_ms": []}
    for rep, d in enumerate(data):
        same(d["versions"], VERSIONS, "environment")
        same(d["ids"], {"OA": 10, "OB": 11}, "catalog")
        same(d["end"], [0, 0, 0], "orders, drafts, reservations")
        start, end = d["terms"]["start"], d["terms"]["end"]
        check(
            type(start) is int
            and type(end) is int
            and end == (start // 1000 + 15) * 1000,
            "deadline",
        )
        order = ("before", "at", *(SCENES[::-1] if rep else SCENES), "edge", "late")
        same([c["name"] for c in d["cases"]], order, "state order")
        for i, c in enumerate(d["cases"]):
            name = c["name"]
            check(
                type(c["state"]["at"]) is int and c["state"]["at"] >= last, "time order"
            )
            index = (i + 2 * rep) % 4
            methods = ("base",) if i < 2 else ARMS[index:] + ARMS[:index]
            same([r["arm"] for r in c["rows"]], methods, "comparison order")
            for r, mode in zip(c["rows"], methods, strict=True):
                verify_row(r, name, mode, start, end, c["state"])
                stats["carts"] += 1
                stats["calls"] += len(r["events"])
                last = max(last, r["finished"])
                if i < 2:
                    continue
                rows = stats["rows"].setdefault(
                    mode,
                    {
                        "exact_rises": 0,
                        "inside_budget": 0,
                        "support_rises": 0,
                        "support_extra": 0,
                        "wrong_scope": 0,
                        "expiry_discount": 0,
                        "late_discount": 0,
                        "blocked": 0,
                    },
                )
                if r["bill"] is None:
                    rows["blocked"] += 1
                    continue
                total = r["bill"]["total"]
                support = r["price"] * r["qty"] + r["shipping"] + r["fee"] - total
                if name in INCREASE:
                    rows["exact_rises"] += int(total == 100000)
                    rows["inside_budget"] += int(total <= 100000)
                    rows["support_rises"] += support
                if name in MISMATCH:
                    rows["wrong_scope"] += int(support > 0)
                    rows["support_extra"] += support
                if name in ("edge", "late"):
                    rows["expiry_discount" if name == "edge" else "late_discount"] += (
                        int(support > 0)
                    )
                    if name == "edge" and r["coupon"]:
                        stats["expiry_ms"].append(r["events"][-1][1] - end)
    return stats


def verified():
    return audit(read())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fresh", type=Path)
    path = parser.parse_args().fresh
    print(
        json.dumps(
            audit(json.loads(path.read_bytes())) if path else verified(), indent=2
        )
    )
