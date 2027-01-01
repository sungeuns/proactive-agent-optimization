"""Reconstruct every checkout assignment and receipt from the public lab evidence."""

import json
import random
from collections import Counter
from functools import lru_cache

from pao.core import require
from tools.zone_offer import render

from .woo import pool_display as display
from .woo import pool_trial as lab
from .woo.screen import inspect
from .woo.zone_coupon import check


@lru_cache
def ranks(jp):
    order = list(range(lab.N))
    random.Random(lab.SEED).shuffle(order)
    return {
        z: tuple(i for i, n in enumerate(order) if (n < jp) == (z == "JP"))[: lab.K]
        for z in lab.COUNTRIES
    }


def source(mask, price=100000):
    return {
        "sku": "UTC",
        "stock": True,
        "price": price,
        "zones": {
            z: {"minimum": 100000, "fee": 15000, "before_coupon": z[0] in mask}
            for z in lab.COUNTRIES
        },
    }


def expected(index, name, cap):
    """Derive test targets independently. No allocation code or trusted inbox counts."""
    jp, actual, given = lab.CASES[index]
    rank = ranks(jp)
    zones = list(lab.COUNTRIES)
    samples = []
    if name in ("text", "block"):
        zones = [z for z in zones if z[0] in given]
    if name == "audit" and len(given) == 1:
        samples = [z for z in zones if z[0] == given]
        zones = [z for z in zones if (z[0] == given) == (given in actual)]
    elif name in ("audit", "pair"):
        samples = list(zones)
        zones = [z for z in zones if z[0] in actual]
    if name == "balanced":
        line = [(z, rank[z][i]) for i in range(cap) for z in sorted(zones)]
    else:
        line = sorted(((z, pos) for z in zones for pos in rank[z]), key=lambda x: x[1])
    return [(z, None) for z in samples] + line[: cap - len(samples)]


def validate_rows(case, name, rows, cap, ready, end, saved):
    _, actual, _ = lab.CASES[case]
    require([(r[0], r[1]) for r in rows] == expected(case, name, cap))
    require(0 <= ready <= end)
    need = []
    results = Counter()
    for zone, pos, beg, got, when, state, cart in rows:
        require(ready <= beg <= got <= when <= end)
        check(cart, 100000, source(actual)["zones"][zone], "save10")
        expected_state = (
            "sample"
            if pos is None
            else ("recorded" if zone[0] in actual else "ineligible")
        )
        require(state == expected_state)
        if state == "recorded":
            need.append([pos, 90000])
            for stop in (2000, 3000):
                if when < stop:
                    results[str(stop)] += 1
        results[state] += 1
        results["checked"] += 1
    require(saved == sorted(need))
    return results


def check_trial(data):
    require(data["registered"] == lab.N and data["orders"] == 0 and data["enroll"] > 0)
    require(data["initial"]["public"] == source("", 150000))
    for z in lab.COUNTRIES:
        check(data["initial"]["carts"][z], 150000, source("")["zones"][z], "save10")
    require(len(data["cases"]) == len(lab.CASES))
    counts = {k: Counter() for k in lab.LANES}
    for i, case in enumerate(data["cases"]):
        jp, actual, given = lab.CASES[i]
        control = case["before"]
        require(case["jp"] == jp and control == case["after"])
        require(
            control["public"] == source(actual) and case["published"] == source(given)
        )
        for z in lab.COUNTRIES:
            check(control["carts"][z], 100000, source(actual)["zones"][z], "save10")
        require(case["native"]["markup"].startswith(case["native"]["html"]))
        require(sorted(case["arms"]) == sorted(lab.LANES))
        j = i % len(lab.LANES)
        require(case["order"] == list(lab.LANES[j:] + lab.LANES[:j]))
        for k in lab.LANES:
            doc = lab.document(k, case["native"], case["published"])
            lab.screen(k, doc)
            r = case["arms"][k]
            counts[k].update(
                validate_rows(
                    i, k, r["checks"], lab.K, r["ready"], r["end"], r["inbox"]
                )
            )
    return counts


def check_event(e):
    i, k = e["case"], e["name"]
    _, actual, given = lab.CASES[i]
    require(e["observed"] == source(actual))
    require(25 <= e["begin"] <= e["ready"] <= e["done"] < 2000)
    check(e["after"], 150000, source(actual)["zones"]["KR"], "save10")
    if k in ("text", "block", "audit"):
        require(e["document"] == render(source(given), typed=k == "block"))
    lab.screen(k, e["document"])
    for z in lab.COUNTRIES:
        zone, pos, t, g, d, state, cart = e["control"][z]
        require(
            z == zone
            and pos is None
            and state == "sample"
            and e["begin"] <= t <= g <= d <= e["done"]
        )
        check(cart, 100000, source(actual)["zones"][z], "save10")
    calls = e["diagnostics"] + e["personal"]
    require(
        all(r[1] is None for r in e["diagnostics"])
        and all(r[1] is not None for r in e["personal"])
    )
    result = validate_rows(
        i, k, calls, len(display.SLOTS), e["ready"], e["done"], e["inbox"]
    )
    require(set(e["screens"]) == set(display.SLOTS))
    for slot, key in enumerate(display.SLOTS):
        s = e["screens"][key]
        user = e["personal"][slot] if slot < len(e["personal"]) else None
        eligible = user is not None and user[0][0] in actual
        score = inspect(s["samples"], start=0, end=2000, eligible=eligible)
        require(s["score"] == score)
        if eligible and user[4] <= 1500:
            require(user[4] <= s["requested_ms"] <= e["done"])
        else:
            require(s["requested_ms"] is None)
        require(not score["confirmed"] or (s["requested_ms"] is not None and eligible))
        result["confirmed"] += int(score["confirmed"])
        result["samples"] += score["counts"]["samples"]
        result.update(score["flags"])
    require(
        len(e["unknown"])
        == sum(v["score"]["counts"]["unknown"] for v in e["screens"].values())
    )
    return result


def check_display(data):
    require(data["orders"] == 0)
    check(data["initial"], 150000, source("")["zones"]["KR"], "save10")
    order = [
        (i, k)
        for n, i in enumerate(display.CASES)
        for k in lab.LANES[n:] + lab.LANES[:n]
    ]
    require([(e["case"], e["name"]) for e in data["events"]] == order)
    counts = {k: Counter() for k in lab.LANES}
    start = 0
    for e in data["events"]:
        require(e["start"] > start + 2)
        start = e["start"]
        counts[e["name"]].update(check_event(e))
    return counts


if __name__ == "__main__":
    for file, checker in ((lab.RESULT, check_trial), (display.RESULT, check_display)):
        for name, row in checker(json.loads(file.read_bytes())).items():
            print(file.name, name, dict(row))
