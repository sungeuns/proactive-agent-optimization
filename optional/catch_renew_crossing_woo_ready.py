"""Audit prepared and single-trip carts, including all prep work."""

import argparse
import json
from itertools import product
from pathlib import Path

from . import catch_renew_crossing_woo as base
from .catch_renew_crossing_woo import IDS, SKU, check, digest, same

PATH = base.PATH.with_name(base.STEM + "-ready.json")
PLAN = base.PLAN.with_name(base.STEM + "-ready-plan.ko.md")
LIVE = base.LIVE.with_name("catch_renew_crossing_woo_ready_live.py")
PINS = {
    PLAN: "34c3c9da733665d408123be46ff759e0685f731e3559d48277ab62bb637185f7",
    LIVE: "ffd52e716bdcbde7a8a0f7a9c8a01ee2a75171de693b55c94a6223c2a6bac830",
    PATH: "1729ae3e72b2edd676aa7a32b63b41ba7505472a1c4b86a78169772f47ebaee4",
}
ARMS = ["ready", "addressed", "one"]
LIMITS = (200, 300, 500)


def read():
    for path, pin in (base.PINS | PINS).items():
        check(digest(path.read_bytes()) == pin, "modified lab evidence")
    return json.loads(PATH.read_bytes())


def audit(doc):
    base.validate_install(doc)
    initial = doc["initial"]
    same(doc["reset"]["counts"], [2, 2, 0], "opening drafts")
    check(
        0 < doc["reset"]["at"] <= initial["at"] < doc["change"]["at"],
        "opening chronology",
    )
    same(initial["rates"], dict.fromkeys(base.SHIPPING, 4000), "opening rates")
    same(
        initial["items"], {k: [IDS[k], 97000, True, True] for k in SKU}, "opening price"
    )
    same(initial["held"], dict.fromkeys(SKU, 0), "opening holds")
    order = list(product(base.SHIPPING, SKU))
    expected = [
        (z, k, arm)
        for i, (z, k) in enumerate(order)
        for arm in ARMS[:2][:: -1 if i % 2 else 1]
    ]
    same(doc["distinct"], len(expected), "independent carts")
    prep = {}
    metrics = iter(doc["metrics"])
    for row, key in zip(doc["openings"], expected, strict=True):
        check(
            set(row) == {"zone", "sku", "arm", "trace", "ns"}, "unexpected opening data"
        )
        same([row[x] for x in ("zone", "sku", "arm")], list(key), "opening order")
        requests = [["GET", "cart", 200]]
        if key[-1] == "addressed":
            requests.append(["POST", "cart/update-customer", 200])
        prep[key] = base.audit_trace(row, requests, 100, metrics)
    # Endpoints use wall-clock milliseconds. Timed requests use monotonic nanoseconds.
    window = doc["change"]["at"] - initial["at"]
    check(
        sum(v["elapsed"] for v in prep.values()) <= (window + 1) * 1_000_000,
        "opening duration",
    )
    runs = {
        stage: {arm: [] for arm in ARMS} for stage in ("prepare", "signal", "total")
    }
    for i, (case, (z, k)) in enumerate(zip(doc["cases"], order, strict=True)):
        same([case["zone"], case["sku"]], [z, k], "case order")
        j = i % 3
        for row, arm in zip(case["rows"], ARMS[j:] + ARMS[:j], strict=True):
            signal = base.audit_row(row, z, k, 100, arm, metrics)
            cost = prep.pop((z, k, arm)) if arm != "one" else {}
            if cost:
                runs["prepare"][arm].append(cost)
            runs["signal"][arm].append(signal)
            runs["total"][arm].append(
                signal | {name: value + signal[name] for name, value in cost.items()}
            )
    check(not list(metrics) and not prep, "excess observations")
    return {
        stage: {
            arm: base.summary(rows, () if stage == "prepare" else LIMITS)
            for arm, rows in arms.items()
            if rows
        }
        for stage, arms in runs.items()
    }


def verify():
    return audit(read())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fresh", type=Path)
    f = parser.parse_args().fresh
    print(json.dumps(audit(json.loads(f.read_bytes())) if f else verify(), indent=2))
