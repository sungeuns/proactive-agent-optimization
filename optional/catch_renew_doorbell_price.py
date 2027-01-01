"""Matched weekly inspections under sparse or correlated public price-hint loss."""

import argparse
import json
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from . import catch_renew_encore_wake as weekly

source = weekly.data
PLAN = source.ROOT / "research/catch-renew-doorbell-price-plan.ko.md"
RESULT = source.ROOT / "results/measured/catch-renew-doorbell-price.json"
PLAN_HASH = "456c3b8e21b6ed420a431d3121d5ed0e0dad39ef4e2980907c4045376e365ea0"
PIN = "4d4270e4c70dcfb7af8922c4bc5a94055b5ed0ed5382d67724ce8aa4f71925da"
SCENARIOS = {
    "ok": (0, 1, 0, 0),
    "late": (0, 1, 0, 1),
    **{
        f"{kind}_{phase}": (lost, period, phase, lag)
        for kind, lost, period, lag in (
            ("single", 1, 5, 0),
            ("burst", 3, 15, 0),
            ("slowburst", 3, 15, 1),
        )
        for phase in (0, 6, 12)
    },
}
RETRIES = {
    "next": (0, 1),
    "third": (0, 3),
    "four": (0, 1, 2, 3),
    "ack": (0, 1, 2, 3),
    "fresh": (0, 1, 2, 3),
}
ARMS = ("plain", "current", "pair", "changes", *RETRIES)
METRICS = (
    "hit",
    "plus",
    "minus",
    "plus_pair",
    "minus_pair",
    "attempted",
    "bytes",
    "read",
    "duplicate",
    "early",
)


def need(ok):
    if not ok:
        raise ValueError("inconsistent price replay")


def wire(*args):
    """Each observation uses one compact numeric JSON line."""
    return len(json.dumps(args, separators=(",", ":")).encode("ascii")) + 1


@dataclass
class Watch:
    prefix: int
    budget: int
    before: int
    prices: list
    truth: list
    later: int
    end: int
    drops: list
    changes: list


def prepare(key, prices, dates):
    first = next((i for i, v in enumerate(prices) if v > 0), None)
    if first is None:
        return None
    cap = prices[first] * 95 // 100
    prior = next(
        (i for i in range(first + 7, len(prices), 7) if 0 < prices[i] <= cap), None
    )
    if prior is None:
        return None
    a = prices[prior + 1 :]
    end = len(a) // 7 * 7
    starts = flag = 0
    truth = [0] * len(a)
    drops, changes = [], []
    prev = prices[prior]
    for i, v in enumerate(a):
        if v <= 0:
            continue
        if prev > cap >= v:
            flag = 1 << starts
            starts += 1
        if v <= cap:
            truth[i] = flag
        if i < end and v != prev:
            fields = (*key, dates[prior + 1 + i])
            payload = wire(*fields, v)
            changes.append((i, v, payload))
            if v < prev:
                drops.append(
                    (
                        i,
                        v,
                        prev > cap >= v,
                        wire(*fields),
                        payload,
                        wire(*fields, prev, v),
                    )
                )
        prev = v
    return Watch(prior + 1, cap, prices[prior], a, truth, starts, end, drops, changes)


def score(w, visits):
    total = 0
    early = 0
    for i in visits:
        total |= w.truth[i]
        early += i % 7 != 6
    return total, early


def change_visits(w, events, lag):
    # Update the last known price on paid reviews too. At most one event/day.
    last = w.before
    visits = []
    j = 0
    for close in range(6, w.end, 7):
        check = close
        paid = False
        while j < len(events) and events[j][0] + lag <= close:
            day, value = events[j]
            now = day + lag
            j += 1
            if not paid and last > w.budget >= value:
                check = now
                paid = True
            last = value
            if check == now and w.prices[now] > 0:
                last = w.prices[now]
        visits.append(check)
        if check == close and w.prices[check] > 0:
            last = w.prices[check]
    return visits


def repeat(w, route, lag, rule, base):
    visits = base.copy()
    sent = size = arrived = duplicates = 0
    for i, _, cross, _, _, n in w.drops:
        accepted = False
        for delay in RETRIES[rule]:
            day = i + delay
            if day >= w.end:
                break
            sent += 1
            now = w.prices[day]
            size += n
            if delay and rule == "fresh":
                # Add one numeric column. 0 denotes unknown, never a free item.
                size += 1 + len(str(max(now, 0)))
            if not route[day]:
                continue
            arrival = day + lag
            if arrival >= w.end:
                break
            if accepted:
                duplicates += 1
                continue
            accepted = True
            arrived += 1
            if cross and (not delay or rule != "fresh" or 0 < now <= w.budget):
                week = arrival // 7
                visits[week] = min(visits[week], arrival)
            if rule == "ack":
                break
    return (*score(w, visits), sent, size, arrived, duplicates)


def simulate(w, phase, scenario):
    lost, period, rotate, lag = scenario
    route = [(phase + w.prefix + d + rotate) % period >= lost for d in range(w.end)]
    base = list(range(6, w.end, 7))
    plain, current, pair = base.copy(), base.copy(), base.copy()
    sent = nplain = ncurrent = npair = arrived = 0
    for i, cost, cross, a, b, c in w.drops:
        sent += 1
        nplain += a
        ncurrent += b
        npair += c
        day = i + lag
        if route[i] and day < w.end:
            arrived += 1
            j = day // 7
            plain[j] = min(plain[j], day)
            if cost <= w.budget:
                current[j] = min(current[j], day)
            if cross:
                pair[j] = min(pair[j], day)
    events = [(i, v) for i, v, _ in w.changes if route[i] and i + lag < w.end]
    changes = change_visits(w, events, lag)
    out = {
        "plain": (*score(w, plain), sent, nplain, arrived, 0),
        "current": (*score(w, current), sent, ncurrent, arrived, 0),
        "pair": (*score(w, pair), sent, npair, arrived, 0),
        "changes": (
            *score(w, changes),
            len(w.changes),
            sum(x[2] for x in w.changes),
            len(events),
            0,
        ),
    }
    for name in RETRIES:
        out[name] = repeat(w, route, lag, name, base)
    return out


def cohort(panel, dates):
    counts = {"first": 0, "later": 0, "blocks": 0, "fixed": 0, "drops": 0, "changes": 0}
    totals = {s: {k: [0] * len(METRICS) for k in ARMS} for s in SCENARIOS}
    for key, prices in panel.items():
        w = prepare(key, prices, dates)
        if w is None:
            continue
        counts["first"] += 1
        counts["later"] += w.later
        counts["blocks"] += w.end // 7
        counts["drops"] += len(w.drops)
        counts["changes"] += len(w.changes)
        if not w.changes:
            continue
        base = score(w, range(6, w.end, 7))[0]
        counts["fixed"] += base.bit_count()
        for tag, scenario in SCENARIOS.items():
            records = simulate(w, 131 * key[0] + key[1], scenario)
            ref = records["pair"][0]
            for name, (hit, early, sent, size, received, dupe) in records.items():
                row = totals[tag][name]
                row[0] += hit.bit_count()
                row[1] += (hit & ~base).bit_count()
                row[2] += (base & ~hit).bit_count()
                row[3] += (hit & ~ref).bit_count()
                row[4] += (ref & ~hit).bit_count()
                row[5] += sent
                row[6] += size
                row[7] += received
                row[8] += dupe
                row[9] += early
    return {
        "counts": counts,
        "results": {
            tag: {k: dict(zip(METRICS, row, strict=True)) for k, row in runs.items()}
            for tag, runs in totals.items()
        },
    }


def build(cache, month):
    panel, meta = source.read(cache, month)
    day = date(2024, month, 1)
    dates = [
        int((day + timedelta(days=i)).strftime("%Y%m%d")) for i in range(meta["days"])
    ]
    result = cohort(panel, dates)
    return {**result, "meta": meta}


def collect(cache):
    return {"plan": source.digest(PLAN), "q2": build(cache, 4), "q3": build(cache, 7)}


def verify(out):
    need(out["plan"] == source.digest(PLAN) == PLAN_HASH)
    need(source.digest(weekly.OUT) == weekly.PIN)
    ref = json.loads(weekly.OUT.read_bytes())["q2"]
    for q in ("q2", "q3"):
        part = out[q]
        counts = part["counts"]
        table = part["results"]
        if q == "q2":
            need(part["meta"] == json.loads(source.RESULT.read_bytes())[q]["meta"])
            need(all(counts[k] == ref[k] for k in ("first", "later", "blocks")))
            need(counts["fixed"] == ref["arms"]["d7"]["found"])
            for tag, suffix in (("ok", ""), ("late", "_late")):
                for arm, rule in (("plain", "drop"), ("pair", "cross")):
                    need(table[tag][arm]["hit"] == ref["arms"][rule + suffix]["found"])
            need(counts["drops"] == ref["arms"]["drop"]["signals"])
        need(set(table) == set(SCENARIOS))
        for tag, rows in table.items():
            need(set(rows) == set(ARMS))
            need(rows["pair"]["attempted"] == counts["drops"])
            need(rows["changes"]["attempted"] == counts["changes"])
            for key, row in rows.items():
                need(set(row) == set(METRICS))
                need(all(type(x) is int and x >= 0 for x in row.values()))
                need(row["hit"] == counts["fixed"] + row["plus"] - row["minus"])
                need(
                    row["hit"]
                    == rows["pair"]["hit"] + row["plus_pair"] - row["minus_pair"]
                )
                need(row["hit"] <= counts["later"] and row["early"] <= counts["blocks"])
                need(row["read"] + row["duplicate"] <= row["attempted"] <= row["bytes"])
                if key in ("ack", "fresh", "four", "next", "third") and tag in (
                    "ok",
                    "late",
                ):
                    need(row["hit"] == rows["pair"]["hit"])
                if key in ("ack", "four"):
                    need(rows["four"]["hit"] == rows["ack"]["hit"])
                    need(rows["four"]["bytes"] >= rows["ack"]["bytes"])
                if tag.startswith("single_") and key == "next":
                    need(row["hit"] == rows["four"]["hit"])
            if tag == "ok":
                need(rows["changes"]["hit"] == rows["pair"]["hit"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=source.CACHE)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.write:
        out = collect(args.cache)
        verify(out)
        RESULT.write_text(json.dumps(out, sort_keys=True, indent=2) + "\n")
        print(source.digest(RESULT))
        return
    need(source.digest(RESULT) == PIN)
    out = json.loads(RESULT.read_bytes())
    verify(out)
    if args.replay:
        need(out == collect(args.cache))
    print("Doorbell Q2 and Q3 signal replay verified")


if __name__ == "__main__":
    main()
