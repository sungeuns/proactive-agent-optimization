"""Independent, offline accounting of loopback HTTP cart timings and unit prices."""

import argparse
import json
from itertools import product
from pathlib import Path
from statistics import median

from .catch_renew_shelfstart_woo import (
    HELD,
    IDS,
    OUT,
    SKU,
    VERSIONS,
    check,
    digest,
    same,
)

ROOT = Path(__file__).resolve().parents[1]
STEM = "catch-renew-crossing-woo"
PATH = ROOT / "results/measured" / (STEM + ".json")
PLAN = ROOT / "research" / (STEM + "-plan.ko.md")
SOURCE = ROOT / "optional/catch_renew_crossing_woo.php"
LIVE = SOURCE.with_name("catch_renew_crossing_woo_live.py")
PINS = {
    PLAN: "847668844ae841e278a0efde933f94d0b95d9e06c3bab3d238b6e350f9fc115b",
    SOURCE: "64c144d9511b42e82beca03ffbc600b00f47bbb0f0723489de39f77a9f9a00df",
    LIVE: "12c1e9a15fb05b55bbcab3ef3555cc3a3a957796a4f74e0b2ae17e001bde7789",
    PATH: "18e4e6d1baa8dcfa94d735ba82e6a37ded62078aacda9b80ad24928cc7247ee5",
}
PRICES = dict(
    zip(SKU, (96000, 95000, 96000, 95999, 96001, 96000, 95999, 96000), strict=True)
)
SHIPPING = {"04524": 4000, "63122": 4001}
ARMS = ["cli", "serial", "batch", "one"]
LAGS = [0, 100]


def read():
    for path, pin in PINS.items():
        check(digest(path.read_bytes()) == pin, "modified lab evidence")
    return json.loads(PATH.read_bytes())


def bill(zone, key):
    if key in ("OW-C", "OW-H"):
        return {"status": 400, "error": HELD if key == "OW-C" else OUT}
    u, s, f = PRICES[key], SHIPPING[zone], int(key == "OW-F")
    return {"status": 201, "unit": u, "shipping": s, "fee": f, "total": u + s + f}


def validate_install(run):
    same(run["versions"], VERSIONS, "versions")
    same(run["ids"], IDS, "fixtures")
    same(run["change"]["counts"], [2, 2, 1], "drafts")
    p = run["public"]
    check(0 < run["change"]["at"] <= p["at"], "chronology")
    same(p["rates"], SHIPPING, "regional prices")
    same(p["held"], {k: int(k == "OW-C") for k in SKU}, "held quantity")
    same(
        p["items"], {k: [IDS[k], PRICES[k], k != "OW-H", True] for k in SKU}, "products"
    )
    same(run["end"], [0, 0, 0], "cleanup")


def audit_row(row, zone, key, lag, arm, metrics):
    check(set(row) == {"arm", "bill", "trace", "ns"}, "unexpected cart data")
    expected = bill(zone, key)
    same(row["arm"], arm, "arm order")
    same(row["bill"], expected, "cart mismatch")
    req = {
        "cli": [],
        "serial": [
            ["GET", "cart", 200],
            ["POST", "cart/update-customer", 200],
            ["POST", "cart/add-item", expected["status"]],
        ],
        "batch": [["GET", "cart", 200], ["POST", "batch", 207]],
        "one": [["POST", "lab-quote", 200]],
        "ready": [["POST", "batch", 207]],
        "addressed": [["POST", "cart/add-item", expected["status"]]],
    }
    cost = audit_trace(row, req[arm], lag, metrics)
    return cost | {"eligible": expected.get("total", 100001) <= 100000}


def audit_trace(row, requests, lag, metrics):
    trace = row["trace"]
    same([x[:3] for x in trace], requests, "unexpected route or status")
    elapsed = row["ns"]
    check(type(elapsed) is int and elapsed > 0, "invalid time")
    cost = rx = tx = cpu = callbacks = 0
    for x in trace:
        check(
            len(x) == 9 and all(type(i) is int and i > 0 for i in x[3:]), "measurements"
        )
        _, path, _, up, down, body, before, wire, after = x
        check(
            up >= 100
            and 1024**2 > down > body + 100
            and body > 10
            and min(before, after) >= lag * 500000,
            "delay or response",
        )
        cost += before + wire + after
        tx += up
        rx += down
        stat = next(metrics, None)
        check(
            isinstance(stat, list)
            and len(stat) == 5
            and all(type(i) is int and i >= 0 for i in stat),
            "wire metrics",
        )
        calls, pre, queries, us, _ = stat
        check(
            calls == {"batch": 3, "lab-quote": 3}.get(path, 1)
            and queries >= pre > 0
            and us > 0,
            "callback counts",
        )
        cpu += us
        callbacks += calls
    check(elapsed >= cost, "impossible latency")
    return {
        "elapsed": elapsed,
        "http": len(trace),
        "tx": tx,
        "rx": rx,
        "cpu": cpu,
        "callbacks": callbacks,
    }


def summary(rows, limits=(300, 500)):
    check(rows, "missing rows")
    result = {
        "items": len(rows),
        "requests": sum(x["http"] for x in rows),
        "rest_callbacks": sum(x["callbacks"] for x in rows)
        if rows[0]["http"]
        else None,
        "sent": sum(x["tx"] for x in rows),
        "received": sum(x["rx"] for x in rows),
        "ms": round(median(i["elapsed"] for i in rows) / 1e6, 3),
        "server_cpu_ms": round(median(i["cpu"] for i in rows) / 1e3, 3)
        if rows[0]["http"]
        else None,
    }
    if not limits:
        return result
    under = [x for x in rows if x["eligible"]]
    return result | {
        "positive": len(under),
        "before": {
            str(t): sum(x["elapsed"] < t * 1000000 for x in under) for t in limits
        },
    }


def audit(doc):
    check(len(doc["runs"]) == 2, "missing installation")
    samples = {lag: {k: [] for k in ARMS} for lag in LAGS}
    for i, run in enumerate(doc["runs"]):
        validate_install(run)
        metrics = iter(run["metrics"])
        order = list(product(SHIPPING, LAGS, SKU))[:: -1 if i else 1]
        for j, (case, (z, lag, key)) in enumerate(
            zip(run["cases"], order, strict=True)
        ):
            same([case[k] for k in ("zone", "lag", "sku")], [z, lag, key], "case order")
            n = (j + 2 * i) % 4
            for row, arm in zip(case["rows"], ARMS[n:] + ARMS[:n], strict=True):
                samples[lag][arm].append(audit_row(row, z, key, lag, arm, metrics))
        check(not list(metrics), "excess measurements")
    return {
        str(lag): {arm: summary(v) for arm, v in arms.items()}
        for lag, arms in samples.items()
    }


def verify():
    return audit(read())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fresh", type=Path)
    f = parser.parse_args().fresh
    print(json.dumps(audit(json.loads(f.read_bytes())) if f else verify(), indent=2))
