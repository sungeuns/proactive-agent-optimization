"""Verify the regional price transitions against native routing, Store API carts and pixels."""

import json
from collections import Counter

from . import lantern_route_run as run
from .lantern_forecast_trial import exact, frames
from .lantern_route_run import (
    CAPS,
    FOCUS,
    ROOT,
    SAMPLES,
    SCHEDULE,
    base,
    canonical,
    need,
    route,
)
from .lantern_terms_trial import timed

FILE = ROOT / "results/measured/lantern-route.json"
PIN = "6d8fda8d8a9668f602419428c4d29bf21c9f9656d629de60b05b0612dd4098e2"


def load():
    raw = FILE.read_bytes()
    need(base.digest(raw) == PIN)
    data = json.loads(raw)
    exact(canonical(data) == raw, True)
    return data


def route_for(config, code):
    def applies(pattern):
        if pattern.endswith("*"):
            return code.startswith(pattern[:-1])
        if "..." in pattern:
            return pattern[:5] <= code <= pattern[-5:]
        return code == pattern

    _, zid = min(
        (order, i)
        for i, (order, rules, _, _) in enumerate(config[1:], 1)
        if not rules or any(applies(p) for p in rules)
    )
    return zid


def terms(config, zid):
    _, _, fee, threshold = config[zid]
    if config[0] >= threshold:
        return 0, f"free_shipping:{2 * zid - 1}"
    return fee, f"flat_rate:{2 * zid}"


def state(config):
    zones = []
    for i, (order, rules, _, _) in enumerate(config[1:], 1):
        charge, method = terms(config, i)
        zones.append(
            {
                "id": i,
                "order": order,
                "patterns": rules,
                "fee": charge,
                "method": method,
            }
        )
    return {
        "id": 10,
        "series": "ShopTrial",
        "sku": "LOC01",
        "unit": config[0],
        "zones": sorted(zones, key=lambda r: (r["order"], r["id"])),
    }


def amount(config, zid):
    return config[0] + terms(config, zid)[0]


def official(config, native):
    expected = state(config)
    example = native[run.topology(expected)]
    runs = example["runs"]
    exact(runs, route.partition(expected))
    need(runs[0][0] == 0 and runs[-1][1] == 99999)
    numbers = {4524, 63122}
    for lo, hi, zid in runs:
        for edge in (lo, hi):
            exact(route_for(config, str(edge).zfill(5)), zid)
            numbers.update(n for n in (edge - 1, edge, edge + 1) if 0 <= n <= 99999)
    exact(
        example["pairs"],
        [[n, route_for(config, str(n).zfill(5))] for n in sorted(numbers)],
    )
    return runs


def reference(record, config, code, lo, hi):
    proof = timed(record, lo, hi)
    need(record[0] <= proof["at"] <= proof["end"] <= record[2])
    zone = route_for(config, code)
    fee, method = terms(config, zone)
    exact(
        [proof["sample"], proof["zone"], proof["adds"], proof["series"]],
        [code, zone, 1, "ShopTrial"],
    )
    need(
        len(proof["sizes"]) == 3
        and all(0 < n < 100000 for n in proof["sizes"])
        and proof["queries"] > 0
    )
    cart = proof["cart"]
    receipt = route.tap.peak.core.cart.receipt(cart)
    exact(
        [
            cart["id"],
            receipt["sku"],
            receipt["unit"],
            receipt["shipping"],
            cart["packages"][0]["rates"][0]["rate_id"],
        ],
        [10, "LOC01", config[0], fee, method],
    )
    return receipt["total"]


def measured_screen(row, code, price):
    need(code in row["screens"])
    sent, raw = row["screens"][code]
    wanted = f"{code}-{price}exact"
    need(all(v in ("blank", "unknown", wanted) for _, v, _ in raw))
    simple = [[start, "exact" if v == wanted else v, end] for start, v, end in raw]
    start = row["edit"][0]
    trace = frames([sent, simple], row["agent"][2], start + 5000)
    need(
        trace["ok"] == 1
        and trace["gap"] <= 100
        and trace["cleared"] < row["public"][1][0]["expires"]
    )
    return {
        "first_ms": trace["first"] - start,
        "visible_ms": trace["visible"],
        "code": code,
        "amount": price,
    }


def metrics(data):
    exact(data["sources"], run.sources())
    exact(data["plugin"], base.digest(run.lab.plugin.package()))
    exact(data["activation"], {"enabled": True, "theme": "ipsum"})
    exact(
        data["store"],
        {
            "database": "11.8.6",
            "db_schema": "11.4.1",
            "php": "8.5.4",
            "timezone": "Asia/Seoul",
            "woocommerce": "11.4.1",
            "wordpress": "7.2",
        },
    )
    exact(data["before"], {"orders": 0, "sessions": 1})
    exact(data["after"], data["before"])
    exact(sorted(data["templates"]), sorted(FOCUS))
    for panel in data["templates"].values():
        exact(sorted(panel.values()), sorted([*run.PANELS, "blank"]))
    exact(sorted(data["native"]), sorted({run.topology(state(c)) for c in SCHEDULE}))
    totals = Counter()
    methods = {
        key: Counter(correct=0, missed=0, wrong=0)
        for key in ("nation", "fixed", "zone", "latest")
    }
    trace = []
    truth = {}
    old = None
    lo = 0
    for i, (config, row) in enumerate(zip(SCHEDULE, data["rows"], strict=True)):
        fresh = state(config)
        runs = official(config, data["native"])
        t = row["edit"][0]
        need(lo <= t)
        close = t + 5000
        saved = timed(row["edit"], t, close)
        exact(saved["ids"], [1, 2, 3, 4])
        need(t <= saved["done"] <= row["edit"][2] + 1)
        packet, info = timed(row["public"], row["edit"][2], close)
        exact(packet["state"], fresh)
        need(
            row["public"][0]
            <= packet["at"]
            <= row["public"][2]
            < packet["expires"]
            <= info["until"] * 1000
        )
        route.verify(old, packet, row["public"][2])
        need(packet["seq"] == i + 1 and all(n > 0 for n in info["queries"]))
        receipts = packet["receipts"]
        exact(len(info["checks"]), len(receipts))
        exact(len(info["queries"]), 1 + int(bool(receipts)))
        totals.update(
            {
                "snapshot": len(info["queries"]),
                "origin_sql": sum(info["queries"]),
                "body": len(route.encode(packet)) + 1,
                "checks": len(receipts),
            }
        )
        for entry, metrics in zip(receipts, info["checks"], strict=True):
            need(
                entry["end"] <= row["public"][2]
                and metrics["adds"] == 1
                and metrics["queries"] > 0
                and len(metrics["sizes"]) == 3
            )
            totals.update(
                {
                    "cart_sql": metrics["queries"],
                    "adds": metrics["adds"],
                    "cart_body": sum(metrics["sizes"]),
                }
            )
        ack = timed(row["agent"], row["public"][2], close)
        need(row["agent"][2] < packet["expires"])
        exact(row["again"], {"duplicate": True, "ready": [], "seq": i + 1})
        if i == 1:
            replay = timed(row["resumed"], row["agent"][2], packet["expires"])
            exact(replay[0], packet)
            exact(replay[1]["checks"], [])
        end = max(item[2] for item in row["truth"]) + 1
        previous = truth
        truth = {
            code: reference(rec, config, code, row["agent"][2], end)
            for code, rec in zip(SAMPLES, row["truth"], strict=True)
        }
        lo = end - 1
        actual = {}
        for rec in row["truth"]:
            proof = rec[1]
            zid = proof["zone"]
            if zid in actual:
                exact(proof["cart"], actual[zid])
            actual[zid] = proof["cart"]
        totals["all_active"] += len({z for a, b, z in runs})
        for rec in receipts:
            exact(rec["cart"], actual[rec["zone"]])
        needed = set()
        falling = set()
        expected = []
        panels = []
        for j, code in enumerate(SAMPLES):
            current = truth[code]
            if not i:
                continue
            prior = SCHEDULE[i - 1]
            last = previous[code]
            zid = route_for(config, code)
            initial = route_for(SCHEDULE[0], code)
            if current < last:
                totals["falling_codes"] += 1
                falling.add(zid)
            pairs = {
                "nation": (amount(prior, 1), amount(config, 1)),
                "fixed": (amount(prior, initial), amount(config, initial)),
                "zone": (amount(prior, zid), current),
                "latest": (last, current),
            }
            for k, cap in enumerate(CAPS):
                yes = current <= cap < last
                if yes:
                    needed.add(zid)
                    totals["hits"] += 1
                    if config[0] == prior[0]:
                        totals["unit_same"] += 1
                    if zid != route_for(prior, code):
                        totals["reassigned"] += 1
                    if (
                        all(terms(config, n) == terms(prior, n) for n in range(1, 5))
                        and config[0] == prior[0]
                    ):
                        totals["only_routes"] += 1
                    expected.append(
                        {
                            "slot": f"s{j:02d}b{k:02d}",
                            "sku": "LOC01",
                            "sample_krw": current,
                            "use_before_ms": packet["expires"],
                        }
                    )
                    if code in FOCUS and cap == 100000:
                        panels.append(measured_screen(row, code, current))
                for method, (a, b) in pairs.items():
                    offer = b <= cap < a
                    right = yes and offer and current == b
                    methods[method].update(
                        {
                            "correct": int(right),
                            "missed": int(yes and not right),
                            "wrong": int(offer and not right),
                        }
                    )
        need(needed <= falling <= {r["zone"] for r in receipts})
        totals["requested"] += len(needed)
        totals["sample_zones"] += len(falling)
        exact(ack, {"seq": i + 1, "ready": expected, "duplicate": False})
        exact(sorted(row["screens"]), sorted(p["code"] for p in panels))
        trace.append(
            {
                "seq": i + 1,
                "prices": list(truth.values()),
                "ready": len(expected),
                "proofs": len(receipts),
                "ms": row["agent"][2] - t,
                "screens": panels,
            }
        )
        old = fresh
    faults = data["faults"]
    exact(faults["changed_during"], True)
    exact(faults["missed_two"], True)
    packet = faults["notice"]
    route.verify(old, packet, max(r["end"] for r in packet["receipts"]))
    exact(packet["state"], state(SCHEDULE[1]))
    exact(
        faults["after"],
        {
            "seq": 26,
            "duplicate": False,
            "ready": [
                {
                    "slot": "s03b11",
                    "sku": "LOC01",
                    "sample_krw": 100000,
                    "use_before_ms": packet["expires"],
                }
            ],
        },
    )
    return {"trace": trace, "methods": methods, "totals": totals}


if __name__ == "__main__":
    report = metrics(load())
    trace = report.pop("trace")
    screens = [d for s in trace for d in s["screens"]]
    print(json.dumps(report, indent=2))
    print(
        len(screens),
        min(d["first_ms"] for d in screens),
        max(d["first_ms"] for d in screens),
        min(d["visible_ms"] for d in screens),
    )
