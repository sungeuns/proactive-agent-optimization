"""Offline validation of blinded mail timing, budgeted decisions and display traces."""

import json
from collections import Counter
from itertools import product
from statistics import median

from pao.core import require
from tools.basket_choice import verify_quote

from .woo import surprise_trial as study
from .woo.screen import decode, inspect


def total(case, tick):
    _, first, _, lag, length, _ = case
    if not first <= tick < first + 5:
        return 140000
    return (
        90000
        if lag is not None and first + lag <= tick < first + lag + length
        else 105000
    )


def best_direct():
    """Enumerate policies allowed one ineligible total before the second decision."""
    fixed = adaptive = 0
    for first, high, shipping in product(range(10), repeat=3):
        if min(high, shipping) <= first:
            continue
        hits = 0
        for case in study.GRID:
            q = total(case, first)
            second = high if q == 140000 else shipping
            hits += q == 90000 or total(case, second) == 90000
        if high == shipping:
            fixed = max(fixed, hits)
        adaptive = max(adaptive, hits)
    return fixed, adaptive


def check_readings(r):
    _, first, hint, _, _, delay = r["case"]
    begin, ready, send = r["worker"]
    require(1000 * first + 10 <= begin <= ready < 1000 * (first + 1))
    require((delay is None) == (send is None))
    require(r["remaining"] == ([2, 2] if delay is None else [0, 0]))
    if send is not None:
        require(len(send) == 2 and send[0]["ack"] <= send[1]["created"])
    require(set(r["readings"]) == {"time", "text"})
    for key, x in r["readings"].items():
        require(x["connect"] <= x["ready"] < 0)
        if send is None:
            require(x["exists"] is x["read"] is x["hint"] is None and "bytes" not in x)
        else:
            msg = send[r["typed"] if key == "time" else 1 - r["typed"]]
            require(
                max(ready, first * 1000 + delay)
                <= msg["created"]
                <= msg["start"]
                <= msg["ack"]
                < 10000
            )
            require(msg["start"] <= x["exists"] <= x["read"] < 10000)
            require(1 <= x["bytes"] <= 65536 and x["hint"] == (first + hint) * 1000)


def verify_cart(r, q, tick, phase):
    expected = total(r["case"], tick)
    price = 150000 if expected == 140000 else 100000
    require(
        verify_quote(q["quote"], "UTC", price, 10000, "required") == ("use", expected)
    )
    require(
        q["total"] == expected
        and 1000 * tick + phase <= q["start"] <= q["end"] < 1000 * (tick + 1)
    )
    if q["total"] == 90000:
        require(q["start"] >= r["release"])


def eligible(r):
    return r["release"] is not None and r["revoked"] is None


def bounds(r):
    _, first, _, lag, span, _ = r["case"]
    if lag is None:
        return first * 1000, (first + 5) * 1000
    return r["release"], (first + lag + span) * 1000


def validate_lane(r, k):
    lane = r["lanes"][k]
    seen = lane["seen"]
    reading = r["readings"]["time" if k == "time" else "text"]
    if k in ("fixed", "dense") or reading["read"] is None:
        require(seen is None)
    else:
        require(type(seen) is int and 0 <= seen < 10)
        require((seen - 1) * 1000 + 250 < reading["read"] <= seen * 1000 + 250)
    checks = []
    sent = r["screens"][k]["requested_ms"]
    receipts = []
    for slot in range(10):
        t = slot * 1000
        if receipts or r["revoked"] is not None and t + 250 >= r["revoked"]:
            break
        available = seen is not None and slot >= seen
        target = (
            reading["hint"] // 1000
            if available and k in ("text", "time", "blend")
            else None
        )
        if not study.due(k, slot, checks, seen if available else None, target):
            continue
        require(len(checks) < len(lane["checks"]))
        q = lane["checks"][len(checks)]
        checks.append(q)
        require(q["slot"] == slot)
        verify_cart(r, q, slot, 250)
        if q["end"] >= t + 650:
            require(q["decision"] == "slow" and q["commit"] is None)
            continue
        require(q["end"] <= q["commit"] < t + 1000)
        if q["total"] == 90000:
            require(q["decision"] == "recorded" and eligible(r))
            receipts.append([len(checks) + 1, 90000])
            if q["commit"] < t + 650:
                require(sent is not None and q["commit"] <= sent < t + 650)
            else:
                require(sent is None)
        else:
            require(q["decision"] == "ineligible")
    require(lane["checks"] == checks and lane["receipts"] == receipts)
    if not receipts:
        require(sent is None)
    data = r["screens"][k]
    start, end = bounds(r)
    score = inspect(data["samples"], start=start, end=end, eligible=eligible(r))
    require(score == data["score"])
    require(set(score["flags"]) <= {"unknown_pixels", "gap"})
    for b in score["brackets"]:
        require(sent is not None and sent <= b["by"] < end)
    samples = decode(data["samples"])
    require(
        [i for i, (_, x) in enumerate(samples) if x == "unknown"]
        == [i for arm, i, _, _ in r["unknown"] if k == arm]
    )


def verify_row(r, n, case, typed):
    require((r["n"], tuple(r["case"]), r["typed"], r["orders"]) == (n, case, typed, 0))
    name, first, _, lag, length, _ = case
    require(
        r["initial"] == r["restored"]
        and verify_quote(r["initial"], "UTC", 150000, 10000, "required")
        == ("use", 140000)
    )
    require(set(r["screens"]) == set(r["lanes"]) == set(study.KEYS))
    require(
        all(
            k in study.KEYS and (v == "unknown" or d > 2) for k, _, d, v in r["unknown"]
        )
    )
    check_readings(r)
    if lag is None:
        require(r["release"] is r["reset"] is None)
    else:
        start = (first + lag) * 1000
        require(start <= r["release"] < start + 250)
        require(start + length * 1000 <= r["reset"] < start + length * 1000 + 250)
        if not lag:
            require(r["release"] == start)
    if name == "revoked":
        require(
            type(r["revoked"]) is int
            and 1050 <= r["revoked"] < 1250
            and r["revoked"] < r["release"]
        )
    else:
        require(r["revoked"] is None)
    for q, t in zip(r["controls"], range(first, first + 5), strict=True):
        verify_cart(r, q, t, 375)
    for k in study.KEYS:
        validate_lane(r, k)


def verify(data, *, cross=False):
    require(data["smtp"] == study.SERVER_PIN and data["wpc"] == study.PIN)
    require(
        data["versions"]["wordpress"] == "7.2"
        and data["versions"]["woocommerce"] == "11.4.1"
    )
    indices = study.CROSS if cross else range(len(study.PLAN))
    for r, n in zip(data["rows"], indices, strict=True):
        verify_row(r, n, study.PLAN[n], (n + n // 6 + int(cross)) % 2)
    return data["rows"]


def crossover(rows, opposite):
    """Pair each selected condition with its own reverse-order measurement."""
    deltas = []
    for i, r in zip(study.CROSS, opposite, strict=True):
        a = rows[i]
        require(a["case"] == r["case"] and a["typed"] != r["typed"])
        readings = [a["readings"], r["readings"]]
        if a["typed"]:
            readings.reverse()
        pair = [x["time"]["read"] - x["text"]["read"] for x in readings]
        deltas.append(pair)
    return deltas


def pair(r):
    """Compare two two-check policies in the anonymous offline viewer."""
    start, end = bounds(r)
    item = {
        "id": r["n"] + 1,
        "eligible": eligible(r),
        "end": end - start,
        "revoked": None if r["revoked"] is None else r["revoked"] - start,
    }
    for name, arm in (("a", "retry"), ("b", "blend")):
        message = r["readings"]["text"]
        first = r["worker"][2]
        s = r["screens"][arm]["score"]
        found = [q for q in r["lanes"][arm]["checks"] if q["decision"] == "recorded"]
        hit = s["confirmed"]
        source = (
            found
            and arm == "blend"
            and (message["read"] is None or message["read"] > found[0]["start"])
        )
        times = {
            "mail": None if source or not first else first[1 - r["typed"]]["created"],
            "arrive": None if source else message["exists"],
            "read": None if source else message["read"],
            "quote": found[0]["end"] if found else None,
            "show": s["brackets"][0]["by"] if hit else None,
        }
        sequence = [x for x in times.values() if x is not None]
        require(sequence == sorted(sequence))
        item[name] = {k: None if v is None else v - start for k, v in times.items()} | {
            "exact": True if hit else None,
            "count": int(hit) if s["coverage"] and not s["flags"] else None,
        }
    return item


def stats(rows, k):
    counts = Counter()
    for r in rows:
        a = r["lanes"][k]
        s = r["screens"][k]["score"]
        counts.update(
            queries=len(a["checks"]),
            saved=len(a["receipts"]),
            hit=int(s["confirmed"]),
            eligible=int(eligible(r)),
        )
        if not eligible(r):
            continue
        if not s["coverage"]:
            counts["unknown"] += 1
        correct = [q for q in a["checks"] if q["total"] == 90000]
        if correct:
            counts["found"] += 1
            if all(q["decision"] == "slow" for q in correct):
                counts["slow"] += 1
    return [counts[x] for x in ("queries", "found", "slow", "saved", "hit", "unknown")]


def describe(rows):
    print(
        "watches",
        len(rows),
        "eligible",
        sum(map(eligible, rows)),
        "queries found slow saved hit unknown",
    )
    for k in study.KEYS:
        print(k, *stats(rows, k))
    scores = [x["score"] for r in rows for x in r["screens"].values()]
    print("samples", sum(s["counts"]["samples"] for s in scores))
    print("orders", sum(r["orders"] for r in rows))
    print("messages", sum(len(r["worker"][2] or []) for r in rows))
    for i in (0, 1):
        pairs = [
            r["readings"]
            for r in rows
            if r["typed"] == i and r["readings"]["text"]["read"] is not None
        ]
        if pairs:
            print(
                "time mailbox",
                i,
                "n",
                len(pairs),
                "median time - text read",
                median(x["time"]["read"] - x["text"]["read"] for x in pairs),
            )


if __name__ == "__main__":
    source = verify(json.loads(study.OUT.read_bytes()))
    print("Fixed and adaptive upper bounds", best_direct())
    for group in (source[: len(study.GRID)], source[len(study.GRID) :]):
        describe(group)
    follow = verify(json.loads(study.CROSS_OUT.read_bytes()), cross=True)
    describe(follow)
    print("time - text by sending order", crossover(source, follow))
