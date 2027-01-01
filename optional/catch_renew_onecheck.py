"""Replay calibrated screens, process arbitration and WooCommerce receipts offline."""

import json
import sys
from collections import Counter, defaultdict
from itertools import product
from statistics import median

from tools import offerwatch_renew_onecheck_offer as offer

from . import catch_renew_clock_cases as seller
from . import catch_renew_onecheck_capture as capture
from . import catch_renew_rechecktime as prev
from .catch_renew_crossing_woo import check, digest, same
from .catch_renew_wave import MS

PINS = {
    "first": "4b5ff6a659bf1fdcae33e0c8fc967c8ab946d816c7ca483cd97523b5b0da2c49",
    "repeat": "0707baa76ca1a107c4c4374a5b3c84bba15478777cebce1668281f285c76e3c6",
}
OUT = capture.path("first").with_name("catch-renew-onecheck.json")
METHODS = ("all", "late", "sku", "revision", "event")
FORMATS = ("html", "json")
EVENTS = ("H7", "H7", "K2", "M3")


def load(mode):
    raw = capture.path(mode).read_bytes()
    same(digest(raw), PINS[mode], "evidence")
    doc = json.loads(raw)
    same(doc["sources"], capture.sources(), "inputs")
    same(doc["mode"], mode, "counterbalance")
    return doc["shop"]


def screen(t, lane, r, k, until):
    start = t["start"]
    low = None
    last = start - 1
    best = 0
    first = None
    for i, frame in enumerate(t["frames"]):
        same(len(frame), 12, "desktops")
        ns, label = frame[lane]
        check(last <= ns and start + i * 25 * MS <= ns < until * MS, "sample")
        check(label in ("blank", k), "pixel match")
        if label != "blank":
            check("issue" in r and r["issue"][0] <= ns, "unexpected display")
            if low is None or ns - last > 100 * MS:
                low = ns
            if first is None:
                first = ns
            best = max(best, ns - low)
        else:
            low = None
        last = ns
    check(last >= t["last"] and low is None, "capture end")
    return first, best >= 500 * MS


def trial(t, sale, i, arm, stats, meter, time_log, seen):
    k, fmt, method = arm
    code = EVENTS[i]
    when = t["row"]["receivedAt"]
    end = (sale["base"] + 30) * 1000
    start, last = t["start"], t["last"]
    same([t["format"], t["method"]], [fmt, method], "arm")
    same(
        t["row"],
        {
            "sku": k,
            "state": "revoked" if k == "OW-G" else "active",
            "cost": 1000,
            "hint": {"reviewAt": when},
            "receivedAt": when,
            "until": end,
        },
        "watch",
    )
    fragment = seller.document(sale["catalog"][k], fmt, True)
    same(t["raw"], offer.encode(fragment, fmt, code), "merchant")
    same(
        offer.read(t["raw"], fmt), {"unit": 96000, "until": end, "event": code}, "terms"
    )
    check(
        sale["ready"] <= when and when * MS < start < last < (end - 1000) * MS, "window"
    )
    same(len(t["results"]), 12, "processes")
    key = {"sku": "any", "revision": f"r{i + 1}"}.get(method, code)
    accepted = (k, fmt, method, key) in seen
    expect = 0 if k == "OW-G" or accepted else (12 if method == "all" else 1)
    owners = 0
    visible = []
    for lane, r in enumerate(t["results"]):
        same(r["key"], key, "arbitration")
        wake, stop = r["wake"], r["returned"]
        check(when * MS <= r["parsed"] <= start <= wake <= stop <= last, "timing")
        if k == "OW-G" or method == "all":
            check("claim" not in r, "no arbitration")
            choice = "hold" if k == "OW-G" else "owner"
        else:
            before, after, choice = r["claim"]
            check(
                wake <= before <= after <= stop and choice in ("wait", "done", "owner"),
                "claim",
            )
            if accepted:
                same(choice, "done", "prior accepted")
        owner = choice == "owner"
        owners += int(owner)
        if owner or method == "late":
            cart = r["cart"]
            check(wake <= cart["start"] < cart["end"] <= stop, "cart timing")
            if method == "late":
                check(cart["end"] <= before, "late")
            elif method != "all":
                check(after <= cart["start"], "early")
            total = prev.quote(cart, k, 100, stats, meter)
            valid = total is not None and total <= 100000 and 101000 - total >= 1000
        else:
            check("cart" not in r, "duplicate request")
        state = ("won" if valid else "rejected") if owner else choice
        same(r["result"], state, "resolution")
        same("issue" in r, state == "won", "display command")
        if state == "won":
            a, b, tag = r["issue"]
            check(
                stop <= a <= b <= last and type(tag) is int and tag > 0, "display time"
            )
            if method != "all":
                seen.add((k, fmt, method, key))
        first, ok = screen(t, lane, r, k, end)
        meter["shown"] += int(first is not None)
        if ok:
            visible.append(first)
    same(owners, expect, "exclusive work")
    meter["trials"] += 1
    meter["qualified"] += len(visible)
    if i in (0, 2):
        meter["opportunities"] += 1
        meter["hits"] += int(bool(visible))
        if visible:
            time_log.append((min(visible) - start) / MS)
    meter["duplicates"] += len(visible) - int(i in (0, 2) and bool(visible))
    return t["frames"][-1][-1][0]


def audit(shop, reverse, meters, delays):
    prev.inspect(shop)
    same(shop["setup"]["counts"], [2, 2, 0], "initial")
    stats = iter(shop["metrics"])
    last = shop["setup"]["at"] * MS
    seen = set()
    for k, q in zip(seller.SKUS, shop["baseline"], strict=True):
        check(last <= q["start"] < q["end"], "initial order")
        same(prev.quote(q, k, -1, stats, Counter()), 101000, "initial price")
        last = q["end"]
    same(len(shop["stages"]), 4, "stages")
    for i, stage in enumerate(shop["stages"]):
        page = stage["sale"]
        check(last <= page["state"]["at"] * MS <= page["ready"] * MS, "release")
        same(page["state"]["counts"], [2, 2, int(i == 3)], "reservation")
        same(list(page["catalog"]), list(seller.SKUS), "catalog")
        for fmt in FORMATS:
            _, ends, _ = seller.read(page, fmt, True)
            same(ends, dict.fromkeys(seller.SKUS, (page["base"] + 30) * 1000), "clock")
        arms = (
            list(product(["OW-A"], FORMATS, METHODS))
            if i < 3
            else list(product(["OW-C", "OW-F", "OW-G"], FORMATS, ["event"]))
        )
        arms = arms[i:] + arms[:i]
        for t, arm in zip(stage["records"], arms[:: -1 if reverse else 1], strict=True):
            check(last <= t["start"], "order")
            key = arm[2] if i < 3 else arm[0]
            last = trial(t, page, i, arm, stats, meters[key], delays[key], seen)
    same(list(stats), [], "log completeness")


def compute():
    meters = defaultdict(Counter)
    delays = defaultdict(list)
    for mode in PINS:
        audit(load(mode), mode == "repeat", meters, delays)
    return {
        "sources": PINS,
        "arms": dict(meters),
        "firstPixelMs": {
            k: {"median": round(median(v), 2), "samples": [round(t, 2) for t in v]}
            for k, v in delays.items()
            if v
        },
    }


if __name__ == "__main__":
    result = compute()
    if sys.argv[1:] == ["--write"]:
        with OUT.open("x") as f:
            json.dump(result, f, sort_keys=True, indent=2)
            f.write("\n")
    same(json.loads(OUT.read_bytes()), result, "measured totals")
    print(json.dumps(result))
