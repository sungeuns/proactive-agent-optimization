"""Evaluate receipt-driven retries on the same anonymized first-view timeline."""

import argparse
import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path
from unittest.mock import patch

from . import lantern_flare_history as f
from . import lantern_rescue_transfer as transfer

MONTHS = transfer.MONTHS[1:]
PLAN = f.PLAN.with_name("lantern-rescue-ack-plan.ko.md")
OUT = transfer.OUT.with_name("lantern-rescue-ack.json")
PIN = "0ac01f9c0abef63d3cf800001bb77053fd53193ecfe7d73c84467148859f6579"
require = f.require
ARMS = {"one": (1, False), "two": (2, False), "shared": (2, True)}


def run(changes, retries, stop, limit, n, joint):
    """Each bin k counts attempts with k earlier received copies of that same event."""
    events = []
    for i, ((t, price, drop), backup) in enumerate(zip(changes, retries, strict=True)):
        losses = (drop, drop, drop) if joint else (drop, *backup)
        for j in range(n + 1):
            events.append((t + j * 30, -i, price, losses[j]))
    hit = stop
    latest = -1
    current = checks = 0
    received = [0] * len(changes)
    tries = [0] * 3
    responses = [0] * 3
    for due, neg, price, drop in sorted(events):
        if due >= stop or due > hit:
            break
        i = -neg
        k = received[i]
        tries[k] += 1
        if drop:
            continue
        responses[k] += 1
        received[i] += 1
        when = due + 5
        if i <= latest or when >= hit:
            continue
        latest = i
        if not 0 < price <= limit:
            continue
        checks += 1
        while current + 1 < len(changes) and changes[current + 1][0] <= when:
            current += 1
        if 0 < changes[current][1] <= limit:
            hit = when
    return hit, checks, tries, responses


def replay(job):
    arms = {
        name: Counter(
            dict.fromkeys(
                (
                    "first",
                    "before_return",
                    "under900",
                    "extra",
                    "t0",
                    "t1",
                    "t2",
                    "r0",
                    "r1",
                    "r2",
                ),
                0,
            )
        )
        for name in ARMS
    }

    def watch(data, changes, start, stop, price, times, retries):
        data["coverage"]["change"] += 1
        limit = 95 * price // 100
        target = f.opportunity(changes, limit, stop)
        data["coverage"]["opportunity"] += target is not None
        for key, (n, joint) in ARMS.items():
            hit, extra, tries, acks = run(changes, retries, stop, limit, n, joint)
            if n == 2:
                prior = f.resend(changes, retries, stop, limit, joint)
                require(
                    (hit, extra, sum(tries), sum(tries) - sum(acks))
                    == (prior[0], prior[2], prior[3], prior[4])
                )
            rec = arms[key]
            rec["extra"] += extra
            if hit != stop:
                require(target and target[0] <= hit < target[1])
                rec["first"] += 1
                rec["before_return"] += stop < start + f.DAY
                rec["under900"] += hit - target[0] < 900
            for j in range(3):
                rec[f"t{j}"] += tries[j]
                rec[f"r{j}"] += acks[j]

    with patch.object(f, "watch", watch):
        key, data = f.replay(job)
    source = f.load()["parts"][key]["coverage"]
    for field in ("watches", "rows", "change", "return", "opportunity"):
        require(source[field] == data["coverage"][field])
    print(key, arms["two"], flush=True)
    return key, arms


def collect(root):
    with ProcessPoolExecutor(2, mp_context=get_context("spawn")) as pool:
        parts = dict(pool.map(replay, [(root, m) for m in MONTHS]))
    return {"parts": parts, "source": f.PIN, "plan": f.history.digest(PLAN)}


def verify(doc):
    ref = f.load()["parts"]
    require(
        set(doc) == {"source", "plan", "parts"}
        and doc["source"] == f.PIN
        and doc["plan"] == f.history.digest(PLAN)
    )
    require(set(doc["parts"]) == set(MONTHS))
    for key, arms in doc["parts"].items():
        require(set(arms) == set(ARMS))
        for name, r in arms.items():
            require(
                set(r)
                == {
                    "first",
                    "before_return",
                    "under900",
                    "extra",
                    "t0",
                    "t1",
                    "t2",
                    "r0",
                    "r1",
                    "r2",
                }
            )
            require(all(type(v) is int and v >= 0 for v in r.values()))
            require(r["before_return"] <= r["first"] <= r["extra"])
            require(r["under900"] <= r["first"])
            t = [r["t" + str(i)] for i in range(3)]
            a = [r["r" + str(i)] for i in range(3)]
            require(all(x >= y for x, y in zip(t, a, strict=True)))
            require(a[0] >= a[1] >= a[2])
            if name == "one":
                require(t[2] == 0)
                require(ref[key]["loss"]["first"] <= r["first"] <= arms["two"]["first"])
                continue
            old = ref[key]["copies" if name == "two" else "shared"]
            for k in ("before_return", "under900", "first", "extra"):
                require(r[k] == old[k])
            require(sum(t) == old["sends"] and sum(a) == old["sends"] - old["lost"])


def load():
    require(f.history.digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes())
    require(f.raw(data) == OUT.read_bytes())
    verify(data)
    return data


def expected(counts, prefix, loss):
    if not 0 <= loss <= 1:
        raise ValueError("Invalid receipt loss")
    return sum(counts[prefix + str(i)] * loss**i for i in range(3))


def summary(data, months=MONTHS):
    source = f.load()
    original = f.combine(source, set(source["parts"]) - set(months))
    base = original["loss"]
    timer = transfer.score(transfer.load())
    compare = Counter()
    for m in months:
        compare.update(timer[m]["calendars"]["relative_last"])
    out = {
        "baseline": f.cost(original, "loss"),
        "alerts": base["first"],
        "timer": {k: compare[k] for k in ("cost", "gain", "under900", "before_return")},
    }
    for k in ARMS:
        r = sum((Counter(data["parts"][m][k]) for m in months), Counter())
        rows = {}
        for loss in (0, 0.1, 1):
            retry = expected(r, "t", loss) - base["sends"]
            acks = expected(r, "r", loss)
            added = retry + r["extra"] - base["extra"]
            rows[str(loss)] = [round(v, 2) for v in (retry, acks, added, added + acks)]
        out[k] = {
            "gain": r["first"] - base["first"],
            "prompt": r["under900"] - base["under900"],
            "return": r["before_return"] - base["before_return"],
            "cost": rows,
        }
    return out


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--archives", type=Path)
    args = p.parse_args()
    data = load()
    if args.archives:
        require(data == collect(args.archives))
    for months in (MONTHS, MONTHS[1:]):
        print(months, summary(data, months))
