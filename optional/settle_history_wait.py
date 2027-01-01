"""Transparent timing sensitivities conditional on meeting a hypothetical batch."""

import argparse
import hashlib
import json
from collections import Counter
from functools import lru_cache

from optional import settle_history as h

REPORT = h.RESULT.with_name("settle-history-wait.json")
TICK = 250
CAP = 1500
LENGTHS = (250, 1000, 1500, 4000)
WINDOWS = (250, 1000, 1500, 3000)
ARMS = ("shop", "category", "sku", "all_three", "fallback4", "fallback16")


@lru_cache
def clock(length, slack, method="deadline", error=0):
    """Enumerate residuals in ms. Deadline policy declines if too long to wait."""
    h.check(length > 0 and slack >= 0 and method in ("deadline", "poll", "drop"))
    score = Counter()
    for r in range(1, length + 1):
        if method == "drop":
            score["lost"] += 1
            continue
        if method == "poll":
            due = (r + TICK - 1) // TICK * TICK
            wait = min(due, slack)
            score["extra"] += wait // TICK
            score["ms"] += wait
            score["lost"] += int(due > slack)
        else:
            wait = max(0, r + error)
            if wait > min(slack, CAP):
                score["lost"] += 1
            else:
                score["ms"] += wait
                score["early"] += int(wait < r)
    return {k: score[k] / length for k in ("ms", "extra", "lost", "early")}


def simulate(c, arm, length, slack, method="deadline", error=0):
    s = clock(length, slack, method, error)
    grp = h.row(c, arm)
    return {
        "wait_mean": round(grp["held"] * s["ms"] / c["n"], 4),
        "extra_reads": round(grp["held"] * s["extra"], 4),
        "lost_valid": round(grp["valid"] * s["lost"], 4),
        "restarted_valid": round(grp["valid"] * (1 - s["lost"]), 4),
        "bad_advanced_before_end": round(
            (c["bad"] - grp["unsafe"]) * s["early"] + grp["unsafe"], 4
        ),
    }


def hidden(c, p, kind="marks"):
    """One shared deadline. All affected fields must vanish to skip waiting."""
    h.check(0 <= p <= 1)
    return {
        state: round(sum(c.get(f"{kind}_{k}_{state}", 0) * p**k for k in (1, 2, 3)), 4)
        for state in ("good", "bad", "gap")
    }


def if_missing(c, p):
    """Detected whole-response loss. Both policies decline when the status is missing."""
    h.check(0 <= p <= 1)
    lost = {
        a: c["good"] * p + c[a + "_good"] * (1 - p)
        for a in ("shop", "sku", "all_three")
    }
    return lost | {"ratio": lost["shop"] / lost["sku"]}


def threshold(c):
    """Share of detected losses, or of devices checking all three, at a tenfold ratio."""
    excess = c["shop_good"] - 10 * c["sku_good"]
    h.check(excess > 0 and c["all_three_good"] > c["sku_good"])
    return {
        "no_status": excess / (excess + 9 * c["good"]),
        "all_three": excess / (10 * (c["all_three_good"] - c["sku_good"])),
    }


def report(data, months):
    c = h.pools(data, months)
    size = h.pools(data, months, "size")
    times = {
        f"{l}/{w}": {a: simulate(c, a, l, w) for a in ARMS}
        for l in LENGTHS
        for w in WINDOWS
    }
    delays = {
        m: {a: simulate(c, a, 4000, 1500, m) for a in ARMS}
        for m in ("drop", "poll", "deadline")
    }
    skew = {
        str(k): simulate(c, "all_three", 1000, 1500, error=k) for k in (-250, 0, 750)
    }
    losses = {
        str(p): {
            "independent": hidden(c, p),
            "all_three": hidden(c, p, "tri"),
            "whole_or_unique_last_bad": round(c["bad"] * p, 4),
        }
        for p in (0.01, 0.1, 0.5)
    }
    width = {
        arm: [
            round(size[arm] / c["n"], 4),
            max(data[k]["size"][arm + "_max"] for k in months),
        ]
        for arm in (
            "sku",
            "category",
            "shop",
            "fallback4",
            "fallback16",
            "truncate4",
            "truncate16",
        )
    }
    return {
        "tests": c["n"],
        "timing": times,
        "waiting": delays,
        "estimation": skew,
        "hidden": losses,
        "missing": {str(p): if_missing(c, p) for p in (0.01, 0.10, 0.50)},
        "threshold": threshold(c),
        "wire": width,
        "inline_ms": round(len(b',"ms":1500') * c["any_edits"] / c["n"], 4),
        "inline_until": round(
            len(b',"until":1800000001500') * c["any_edits"] / c["n"], 4
        ),
    }


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--save", action="store_true")
    args = cli.parse_args()
    h.check(hashlib.sha256(h.RESULT.read_bytes()).hexdigest() == h.EXPECTED)
    data = json.loads(h.RESULT.read_bytes())
    h.verify(data)
    d = {"first": report(data, h.OLD), "additional": report(data, [h.NEW])}
    if args.save:
        REPORT.write_text(json.dumps(d, separators=(",", ":")) + "\n")
    h.check(d == json.loads(REPORT.read_bytes()))
    print(d["first"]["waiting"], d["first"]["hidden"])


if __name__ == "__main__":
    main()
