"""Validate projected product and cart evidence. Never starts a store."""

import hashlib
import json
from collections import Counter
from statistics import median

from optional import scarcity_check as s
from optional.scarcity_check import same, stamp
from tools.sale_times import require

REPORT = s.REPORT.with_name("handoff-woo.json")
CASES = ("same", "shipping", "flush", "class", "up", "down", "regular", "empty")


def read():
    raw = REPORT.read_bytes()
    data = json.loads(raw)
    require(
        raw
        == json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
    )
    return data


def terms(name):
    return {
        "price": {"up": 99000, "down": 95000}.get(name, 97500),
        "stock": int(name != "empty"),
        "flat": 4000 if name in ("shipping", "flush") else 2500,
        "extra": 4000 if name == "class" else 0,
        "sale": name != "regular",
    }


def edit(packet, name, left, epoch):
    require(set(packet) == {"begin", "done", "state"})
    begin = stamp(packet["begin"], left)
    after = stamp(packet["done"], begin + 1)
    state = packet["state"]
    at = stamp(state["at"], epoch)
    require(type(state["changed"]) is bool)
    same(state, terms(name) | {"at": at, "changed": state["changed"]})
    if name != "reset":
        same(state["changed"], name == "flush")
    return after, at


def call(log, path, left, status, length=None, other=False):
    begin = stamp(log[1], left)
    end = stamp(log[2], begin + 1)
    request = {"products": 0, "cart": 0, s.UPDATE: 156 if other else 152, s.ADD: 22}[
        path
    ]
    if length is None:
        length = stamp(log[5], 100, 10000)
    same(log, [path, begin, end, status, request, length])
    return end


def product(packet, name, hidden, left):
    require(set(packet) == {"call", "product"})
    state = terms(name)
    prices = s.PRICES | {
        "price": str(state["price"]),
        "sale_price": str(state["price"]),
    }
    if name == "regular":
        prices["regular_price"] = "97500"
    expected = {
        "id": 10,
        "sku": "LAST-LAMP",
        "on_sale": state["sale"],
        "prices": prices,
        "is_purchasable": True,
        "is_in_stock": bool(state["stock"]),
        "is_on_backorder": False,
        "low_stock_remaining": s.low(state["stock"], hidden),
    }
    same(packet["product"], expected)
    return call(packet["call"], "products", left, 200, s.size([expected]))


def cart(packet, name, hidden, left, old=False, other=False):
    require(set(packet) == {"calls", "rates", "seen"})
    state = terms(name)
    paths = ["cart"] if old else ["cart", s.UPDATE, s.ADD]
    for log, rate, path in zip(packet["calls"], packet["rates"], paths, strict=True):
        stamp(rate, 0, 10)
        status = (201 if state["stock"] else 400) if path == s.ADD else 200
        length = None
        if not old and path == "cart":
            length = 1009
        if not old and path == s.UPDATE:
            length = 1025 if other else 1019
        if old or path == s.ADD:
            length = (
                {"empty": 3035, "down": 2871, "regular": 2870}.get(name, 2872)
                if not other
                else 2467
            ) + (3 if hidden else 0)
        if status == 400:
            length = 170
        left = call(log, path, left, status, length, other)
    same(
        packet["rates"],
        [int(name in ("flush", "up", "down"))] if old else [0, 0, state["stock"]],
    )
    seen = packet["seen"]
    expected = s.expected(state["stock"], hidden, not old)
    if "reject" not in expected:
        unit = state["price"]
        shipping = state["flat"] + state["extra"]
        if old and name in ("shipping", "class"):
            shipping = 2500
        expected.update(
            unit=str(unit),
            shipping=str(shipping),
            total=str(unit + shipping),
            selected=[str(shipping)],
            calculated=True,
            valid=bool(state["stock"]) and [unit, shipping] == [97500, 2500],
        )
        if other:
            expected.update(
                shipping="0", total=str(unit), selected=[], calculated=True, valid=False
            )
    same(seen, expected)
    return left


def verify(data):
    same(data["versions"], s.read()["versions"])
    require(set(data) == {"versions", "rows", "opened"})
    left = epoch = opened = 0
    schedule = [(hidden, name) for hidden in (False, True) for name in CASES]
    for row, (hidden, name) in zip(data["rows"], schedule, strict=True):
        same([row["hidden"], row["change"]], [hidden, name])
        keys = {
            "hidden",
            "change",
            "reset",
            "before",
            "confirmed",
            "edit",
            "after",
            "old",
            "fresh",
            "control",
        }
        if name in ("same", "shipping"):
            keys.add("other")
        require(set(row) == keys)
        left, epoch = edit(row["reset"], "reset", left, epoch)
        left = product(row["before"], "same", hidden, left)
        left = cart(row["confirmed"], "same", hidden, left)
        left, epoch = edit(row["edit"], name, left, epoch)
        left = product(row["after"], name, hidden, left)
        order = ["fresh", "old"] if hidden else ["old", "fresh"]
        for k in order + ["control"] + (["other"] if "other" in row else []):
            left = cart(row[k], name, hidden, left, k == "old", k == "other")
        same(row["fresh"]["seen"], row["control"]["seen"])
        opened += 3 + int("other" in row)
    same(data["opened"], opened)
    return left


def costs(rows):
    calls = [
        event
        for row in rows
        for obj in row.values()
        if type(obj) is dict
        for event in ([obj["call"]] if "call" in obj else obj.get("calls", []))
    ]
    return {
        "calls": len(calls),
        "request": sum(e[4] for e in calls),
        "response": sum(e[5] for e in calls),
    }


def replay(data):
    verify(data)
    counters = {}
    times = {}
    detail = []
    for row in data["rows"]:
        name = row["change"]
        public = row["before"]["product"] == row["after"]["product"]
        old = row["old"]["seen"]["valid"]
        new = row["fresh"]["seen"].get("valid", False)
        truth = terms(name) == terms("same")
        require(truth == (public and row["control"]["seen"].get("valid", False)))
        get = [row["after"]["call"]]
        prior = row["old"]["calls"]
        opened = row["fresh"]["calls"]
        arms = {
            "unchanged": (True, []),
            "product": (public, get),
            "old": (old, prior),
            "new": (new, opened),
            "product_old": (public and old, get + (prior if public else [])),
            "product_new": (public and new, get + (opened if public else [])),
        }
        detail.append([name, row["hidden"], public, old, new, truth])
        for label, (accepted, logs) in arms.items():
            out = counters.setdefault(label, Counter())
            out.update(
                ok=int(accepted and truth),
                miss=int(not accepted and truth),
                wrong=int(accepted and not truth),
                stopped=int(not accepted and not truth),
                calls=len(logs),
                request=sum(c[4] for c in logs),
                response=sum(c[5] for c in logs),
            )
            if logs:
                times.setdefault(label, []).append(sum(c[2] - c[1] for c in logs))
    delays = [
        r["edit"]["done"] - r["confirmed"]["calls"][-1][2]
        for r in data["rows"]
        if r["change"] != "same"
    ]
    return {
        "total": costs(data["rows"]),
        "after_confirmation_ms": [min(delays), max(delays)],
        "arms": counters,
        "ms": {k: [min(t), median(t), max(t)] for k, t in times.items()},
        "truth_table": detail,
    }


RATES = REPORT.with_name("handoff-rates.json")
PLUGIN = REPORT.parents[1] / "woocommerce/offerwatch-sprint/offerwatch-sprint.php"


def read_rates():
    raw = RATES.read_bytes()
    result = json.loads(raw)
    require(
        raw
        == json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode()
        + b"\n"
    )
    return result


def verify_rates(data):
    """Frozen regression checks against the eight independent pre/post pairs."""
    require(set(data) == {"versions", "plugin", "rows", "opened", "challenges"})
    same(data["versions"], s.read()["versions"])
    same(data["plugin"], hashlib.sha256(PLUGIN.read_bytes()).hexdigest())
    same([data["opened"], data["challenges"]], [24, 8])
    slots = ("first", "sibling", "old", "tag", "after", "sentinel", "new")
    left = epoch = 0
    for row, name in zip(data["rows"], CASES, strict=True):
        require(set(row) == {"change", "edit", *slots})
        same(row["change"], name)
        epoch = stamp(row["edit"]["at"], epoch)
        same(row["edit"], terms(name) | {"changed": name == "flush", "at": epoch})
        for slot in slots:
            item = row[slot]
            stage = "same" if slot in ("first", "sibling") else name
            terms_now = terms(stage)
            opening = slot in ("first", "sibling", "new")
            rejected = opening and stage == "empty"
            ordinary = slot in ("old", "sentinel")
            tagged = slot == "tag" and stage != "empty"
            calculated = (
                (stage in ("flush", "up", "down")) if ordinary else not rejected
            )
            route = ["cart", s.UPDATE, s.ADD] if opening else ["cart"]
            logs = item["calls"]
            for entry, path in zip(logs, route, strict=True):
                status = (400 if rejected else 201) if path == s.ADD else 200
                length = {"empty": 3035, "down": 2871, "regular": 2870}.get(stage, 2872)
                if rejected:
                    length = 170
                if opening:
                    length = {"cart": 1009, s.UPDATE: 1019, s.ADD: length}[path]
                left = call(entry, path, left, status, length)
            expected = s.expected(terms_now["stock"], False, opening)
            details = {}
            if not rejected:
                shipping = terms_now["flat"] + terms_now["extra"]
                if ordinary and stage in ("shipping", "class"):
                    shipping = 2500
                unit = terms_now["price"]
                expected.update(
                    unit=str(unit),
                    shipping=str(shipping),
                    total=str(unit + shipping),
                    valid=bool(terms_now["stock"])
                    and [unit, shipping] == [97500, 2500],
                )
                details = {
                    "sale": None,
                    "prices": [
                        str(unit),
                        "97500" if stage == "regular" else "125000",
                        str(unit),
                    ],
                }
            same(
                item,
                {
                    "calls": logs,
                    "rates": int(calculated),
                    "private": tagged,
                    "echo": tagged,
                    "seen": expected,
                    **details,
                },
            )


def rate_summary(data):
    verify_rates(data)
    result = {"total": costs(data["rows"])}
    for slot in ("old", "tag", "after", "sentinel", "new"):
        jobs = [r[slot] for r in data["rows"]]
        durations = [sum(c[2] - c[1] for c in j["calls"]) for j in jobs]
        result[slot] = {
            "calls": sum(len(j["calls"]) for j in jobs),
            "response": sum(c[5] for j in jobs for c in j["calls"]),
            "ms": [min(durations), median(durations), max(durations)],
            "echo": sum(j["echo"] for j in jobs),
            "rate_runs": sum(j["rates"] for j in jobs),
            "money_pass": [
                r["change"] for r in data["rows"] if r[slot]["seen"].get("valid")
            ],
            "also_discount": [
                r["change"]
                for r in data["rows"]
                if r[slot]["seen"].get("valid")
                and int(r[slot]["prices"][1]) > int(r[slot]["prices"][0])
            ],
        }
    return result


if __name__ == "__main__":
    print(
        json.dumps(
            {"ordinary": replay(read()), "sprint": rate_summary(read_rates())}, indent=2
        )
    )
