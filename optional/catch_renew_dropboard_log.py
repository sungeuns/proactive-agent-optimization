"""Verify independently replayable Woo snapshots and separate history from action."""

import argparse
import json
from hashlib import sha256

from . import catch_renew_dropboard_log_capture as capture
from . import catch_renew_dropboard_woo as base
from .catch_renew_shelfstart_woo import check, same

PIN = "6865d98dc1965fb08e6778d4702684c6ba012c6cc3b77b6763dcd85c8fc9f9af"
PLAN = ["timer", "C105", "timer", "D100", "D120", "timer", "D120", "Z105"]
TARGETS = ("OW-C", "OW-D")


def read():
    raw = capture.OUT.read_bytes()
    check(sha256(raw).hexdigest() == PIN, "log capture drift")
    return json.loads(raw)


def amounts(csv):
    return {
        s: int(p) for _, _, s, p in (line.split(",") for line in csv.splitlines()[1:])
    }


def replay(visits, method, history):
    previous = {}
    found = []
    eligible = []
    samples = []
    for i, v in enumerate(visits, 1):
        if method not in v:
            continue
        q = v[method]
        samples.append(q["end"] - q["begin"])
        result = q["value"]
        current = amounts(result if method == "direct" else result["now"])
        entries = [amounts(row) for row in result["rows"]] if history else []
        for row in [*entries, current]:
            for sku in TARGETS:
                if previous.get(sku, 0) > 110000 >= row[sku]:
                    found.append([sku, i])
                    cart = v["carts"][sku]["result"]["total_price"]
                    if row[sku] == current[sku] == int(cart):
                        eligible.append([sku, i])
            previous = row
    return {
        "calls": len(samples),
        "cli_ms": sum(samples),
        "found": found,
        "current": eligible,
    }


def audit(doc):
    same(doc["sources"], capture.sources(), "source drift")
    shop = doc["shop"]
    old = base.read()["shop"]
    for k in ("versions", "ids", "close"):
        same(shop[k], old[k], k)
    same(shop["future"], [1, 0], "unknown cursor")
    visits = shop["visits"]
    original = old["frames"]
    previous = 1
    records = []
    cursors = {"fast": 0, "slow": 0}
    for i, (step, v) in enumerate(zip(PLAN, visits, strict=True)):
        same(v["step"], step, "step order")
        expected_keys = {"step", "fast", "carts"}
        prices = dict.fromkeys(base.SKUS, 120000)
        if i >= 1:
            prices["OW-C"] = 105000
        if i == 3:
            prices["OW-D"] = 100000
        now = base.encode(i, prices)
        if step != "timer":
            expected_keys.add("edit")
            w = v["edit"]
            previous = base.clock(w["begin"], previous)
            same(w["changes"], [] if i == 6 else ["regular_price", "price"], "no-op")
            approved = step != "Z105"
            same(len(w["signals"]), int(approved), "ignored signal")
            if approved:
                previous = base.clock(w["signals"][0], previous)
                records.append(now)
            previous = base.clock(w["end"], previous)
        else:
            expected_keys.update(("slow", "direct"))
        if step == "D100":
            expected_keys.add("retry")
        same(sorted(v), sorted(expected_keys), "observations")
        for method in ("direct", "slow", "fast", "retry"):
            if method not in v:
                continue
            q = v[method]
            previous = base.clock(q["end"], base.clock(q["begin"], previous))
            if method == "direct":
                expected = now
            elif method == "retry":
                expected = v["fast"]["value"]
            else:
                expected = {
                    "next": len(records),
                    "rows": records[cursors[method] :],
                    "now": now,
                }
                cursors[method] = len(records)
            same(q["value"], expected, "full retained snapshot and current")
        same(sorted(v["carts"]), list(TARGETS), "guest coverage")
        for sku in TARGETS:
            previous = base.verify_cart(v["carts"][sku], prices[sku], previous)
            if i < 6:
                ref = original[[0, 14, 15, 16, 17, 18][i]]["carts"][sku]["result"]
                same(v["carts"][sku]["result"], ref, "matched Woo price path")
    start = visits[3]["edit"]["end"]
    return {
        "stored": len(records),
        "cart_checks": len(visits) * 2,
        "D_ms_from_save": {
            "poll": visits[3]["fast"]["end"] - start,
            "basket": visits[3]["carts"]["OW-D"]["end"] - start,
            "next_write": visits[4]["edit"]["begin"] - start,
            "timer_log": visits[5]["slow"]["end"] - start,
        },
        "timer": replay(visits, "direct", False),
        "timer_log": replay(visits, "slow", True),
        "fast_log": replay(visits, "fast", True),
        "same_fast_current_only": replay(visits, "fast", False),
        "retry_ms": visits[3]["retry"]["end"] - visits[3]["retry"]["begin"],
    }


def compute():
    return audit(read())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    print(json.dumps(audit(capture.live()) if args.live else compute(), indent=2))
