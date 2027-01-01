"""Compare wake schedules for synchronized public exports under a common read cap."""

import argparse
import json
import sys
from calendar import monthrange
from collections import Counter, defaultdict
from itertools import chain

from tools import lantern_latch_pulse_pace as pace
from tools import lantern_latch_pulse_pool as pool
from tools.sale_times import require, unique

from . import lantern_latch_pulse_pace_clock as clock
from . import lantern_latch_pulse_pace_oracle as oracle
from . import lantern_latch_pulse_pool_field as field
from . import lantern_latch_pulse_pool_visits as visits

q = field.q
STEM = "lantern-latch-pulse-pace"
PLAN = q.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = q.BASE / f"{STEM}.json"
PLAN_SHA = "0d10ee917f4ae2bdfa1f44cc791055eb4d3b81749bf5689b07581d161f6fb8d3"
PIN = "c9a95f2f995466133ffb4f7fbcecef9f9b7f053c71b1609ea2dfaf8965bc6aa3"
NEW = {
    "mar": (
        "2025-03",
        "b908c912a6d25b0d9171bebadac6373bdc5bdc5a5990256066014bfb57d89a2b",
    ),
    "may": (
        "2026-05",
        "6c5f40ab19c9c99dd773e92f1c621080bc230a0609844c005826197d3c0c0d5d",
    ),
}
PANELS = {
    "feb": ("2025-02", field.NEW["2025-02"]),
    "sep": ("2026-09", field.NEW["2026-09"]),
    **NEW,
}
CREDIT = field.CREDIT["pricecatcher"] | {
    "sha256": dict(PANELS.values()),
    "changes": "Selected price series with matching dates and simulated private budgets, public hint bodies and limited reads. No notifications or user data.",
}
SAMPLES = {"all": (95, 10), "one": (95, 1), "low": (90, 10), "high": (99, 10)}
ARMS = {
    "periodic": ("clock", None),
    "trained": ("clock", None),
    "bell": ("first", "bell"),
    "items": ("first", "items"),
    "band": ("first", "band"),
    "range": ("first", "range"),
    "spread": ("spread", "range"),
    "pool_bell": ("pool", "bell"),
    "pool_band": ("pool", "band"),
    "pool_range": ("pool", "range"),
    "late": ("pool", "late"),
    "lost": ("pool", "lost"),
}
METRICS = (
    "reads",
    "fewer",
    "more",
    "zero",
    "max_reads",
    "bytes",
    "signals",
    "hint_bytes",
    "discarded",
    "possible",
    "current",
    "found",
    "missed",
    "won",
    "lost",
    "better",
    "worse",
    "last",
    "early",
    "wrong",
)
PERIODIC = (10, 15, 20, 25)


def groups(key):
    month, sha = PANELS[key]
    raw = field.d.daily(month, sha, monthrange(*map(int, month.split("-")))[1])
    support, paths = field.panel.cohorts(raw, 25)
    buckets = defaultdict(list)
    for (_, mask), rows in paths.items():
        for i in range(0, len(rows) - 9, 10):
            buckets[mask].append([tuple(r) for r in rows[i : i + 10]])
    packs = [
        blocks[i : i + 32]
        for blocks in buckets.values()
        for i in range(0, len(blocks), 32)
    ]
    return support | {
        "groups": sum(map(len, packs)),
        "packs": len(packs),
        "days": len(buckets),
        "multi": sum(len(x) for x in packs if len(x) > 1),
    }, packs


def wires(block):
    initial = tuple(row[0] for row in block)
    book = pool.Book(10, 4)
    history = {}
    prior = initial
    payloads = {k: {} for k in ("bell", "items", "band", "range")}
    for t, now in enumerate(zip(*block, strict=True), 1):
        book.push(now)
        if t > 5:
            raw = pool.p.encode(book.records())
            history[t] = (json.loads(raw), len(raw))
            for k, series in payloads.items():
                series[t] = pace.hint.encode(k, t, initial, prior, now)
        prior = now
    return initial, history, payloads


def annotate(block, wire, caps):
    initial, history, payloads = wire
    cases = set()
    active = {}
    frames = {}
    for t in range(6, 26):
        rec, nbytes = history[t]
        hits = {}
        now = tuple(row[t - 1] for row in block)
        book = pool.Book.restore(t, 4, "shared", rec, now)
        outcomes = []
        starts = 0
        for j, cap in enumerate(caps):
            if cap is None:
                continue
            if now[j] > cap:
                active.pop(j, None)
            elif block[j][t - 2] > cap:
                active[j] = t
                cases.add((j, t))
                starts += 1
            exact = book.query(j, cap, 5)
            require(exact == pool.UNKNOWN or exact == active.get(j))
            if j in active:
                outcomes.append((j, active[j], exact))
        for kind, data in payloads.items():
            hits[kind] = pace.hint.match(kind, t, initial, caps, data[t])
        require(hits["range"] == starts <= hits["band"] <= hits["items"])
        frames[t] = (nbytes, outcomes, hits)
    return cases, frames


def pooled_bound(curves):
    # Independent per-catalog interval optima. Convolve with one shared budget.
    budget = len(curves) * 4
    best = [0] * (budget + 1)
    for curve in curves:
        size = curve.index(curve[-1])
        for j in range(budget, 0, -1):
            best[j] = max(best[j - i] + curve[i] for i in range(min(j, size) + 1))
    return best[-1]


def schedule(packets, frames, rule, mode, times):
    quota = pace.Quota(len(frames), 20, 4, rule, tuple(t - 5 for t in times))
    when = [[] for _ in frames]
    counts = [Counter() for _ in frames]
    for t in range(6, 26):
        batch = []
        for i, data in enumerate(frames):
            hit = 0
            if mode:
                k = "range" if mode in ("late", "lost") else mode
                body = packets[i][2][k][t]
                if body:
                    counts[i]["hint_bytes"] += len(body)
                    counts[i]["signals"] += 1
                hit = data[t][2][k]
                if mode == "late":
                    counts[i]["discarded"] += int(t == 25 and bool(body))
                    hit = data[t - 1][2][k] if t > 6 else 0
                if mode == "lost" and body and counts[i]["signals"] % 10 == 0:
                    counts[i]["discarded"] += 1
                    hit = 0
            batch.append(hit)
        for i in quota.take(t - 5, batch):
            when[i].append(t)
    require(sum(map(len, when)) <= len(frames) * 4)
    if rule != "pool":
        require(all(len(row) == 4 for row in when))
    return when, counts


def noted(block, caps, events, frames, when):
    result = Counter(
        reads=len(when),
        fewer=int(len(when) < 4),
        more=int(len(when) > 4),
        zero=int(not when),
    )
    found = set()
    prior = 5
    for t in when:
        size, outcomes, _ = frames[t]
        result["bytes"] += size
        for j, start, answer in outcomes:
            if start <= prior:
                continue
            result["possible"] += 1
            result["current"] += block[j][prior - 1] > caps[j]
            if answer not in (None, pool.UNKNOWN):
                require(
                    answer == start and (j, start) in events and (j, start) not in found
                )
                found.add((j, start))
                result["last"] += start > 20
                result["early"] += start == t
        prior = t
    result["found"] = len(found)
    result["missed"] = len(events) - len(found)
    return found, result


def blank():
    return {
        "episodes": 0,
        "final_quarter": 0,
        "oracle": 0,
        "pooled_oracle": 0,
        "arms": {k: dict.fromkeys(METRICS, 0) for k in ARMS},
    }


def assess(result, blocks, packets, trained, sample):
    pct, width = SAMPLES[sample]
    caps = [
        tuple(row[0] * pct // 100 if j < width else None for j, row in enumerate(block))
        for block in blocks
    ]
    curves = [
        oracle.curve(block, watch, 5, 20)
        for block, watch in zip(blocks, caps, strict=True)
    ]
    known = [annotate(*args) for args in zip(blocks, packets, caps, strict=True)]
    events, frames = zip(*known, strict=True)
    require(
        all(curve[-1] == len(row) for row, curve in zip(events, curves, strict=True))
    )
    result["episodes"] += sum(map(len, events))
    result["final_quarter"] += sum(t > 20 for row in events for _, t in row)
    result["oracle"] += sum(curve[4] for curve in curves)
    upper = pooled_bound(curves)
    result["pooled_oracle"] += upper
    baseline = []
    for arm, (rule, mode) in ARMS.items():
        times = PERIODIC if arm == "periodic" else trained if arm == "trained" else ()
        visits_by_group, counts = schedule(packets, frames, rule, mode, times)
        total = result["arms"][arm]
        available = 0
        for i, when in enumerate(visits_by_group):
            found, row = noted(blocks[i], caps[i], events[i], frames[i], when)
            require(row["possible"] <= curves[i][len(when)])
            available += row["possible"]
            if arm == "periodic":
                baseline.append(found)
            row["won"] = len(found - baseline[i])
            row["lost"] = len(baseline[i] - found)
            row["better"] = int(len(found) > len(baseline[i]))
            row["worse"] = int(len(found) < len(baseline[i]))
            total["max_reads"] = max(total["max_reads"], len(when))
            for key, value in chain(row.items(), counts[i].items()):
                total[key] += value
        require(available <= upper)


def measure():
    require(q.digest(PLAN.read_bytes()) == PLAN_SHA)
    report = {"credit": CREDIT, "plan": PLAN_SHA, "panels": {}}
    for name in PANELS:
        print(name, file=sys.stderr, flush=True)
        support, packs = groups(name)
        require(packs and all(1 <= len(p) <= 32 for p in packs))
        if name == "feb":
            trained, coverage = clock.train(chain.from_iterable(packs))
            report["trained"] = list(trained)
            report["training_hits"] = coverage
            print(trained, coverage, file=sys.stderr, flush=True)
        results = {s: blank() for s in (SAMPLES if name in NEW else ["all"])}
        for pack in packs:
            packets = list(map(wires, pack))
            for sample, result in results.items():
                assess(result, pack, packets, trained, sample)
        report["panels"][name] = {"support": support, "results": results}
        print(
            name,
            support["groups"],
            results["all"]["episodes"],
            file=sys.stderr,
            flush=True,
        )
    check(report)
    return report


def totals(doc, keys=tuple(NEW), sample="all"):
    data = [doc["panels"][name]["results"][sample] for name in keys]
    counts = blank()
    for result in data:
        for key in result.keys() - {"arms"}:
            counts[key] += result[key]
        for arm, row in result["arms"].items():
            for k, v in row.items():
                if k == "max_reads":
                    counts["arms"][arm][k] = max(counts["arms"][arm][k], v)
                else:
                    counts["arms"][arm][k] += v
    return counts


def check(doc):
    require(q.digest(PLAN.read_bytes()) == PLAN_SHA == doc["plan"])
    require(doc["credit"] == CREDIT and doc["panels"].keys() == PANELS.keys())
    require(
        len(doc["trained"]) == len(set(doc["trained"])) == 4
        and sorted(doc["trained"]) == doc["trained"]
    )
    require(all(type(t) is int and 6 <= t <= 25 for t in doc["trained"]))
    previous = visits.read()["panels"]
    for name, panel in doc["panels"].items():
        support = panel["support"]
        blocks = support["groups"]
        require(
            0 < support["days"] <= support["packs"] <= blocks
            and support["multi"] <= blocks
        )
        require(set(panel["results"]) == (set(SAMPLES) if name in NEW else {"all"}))
        for result in panel["results"].values():
            episodes = result["episodes"]
            require(0 <= result["oracle"] <= result["pooled_oracle"] <= episodes)
            require(0 <= result["final_quarter"] <= episodes)
            require(result["arms"].keys() == ARMS.keys())
            base = result["arms"]["periodic"]["found"]
            for arm, row in result["arms"].items():
                rule, mode = ARMS[arm]
                require(
                    set(row) == set(METRICS)
                    and all(type(v) is int and v >= 0 for v in row.values())
                )
                require(row["found"] + row["missed"] == episodes)
                require(row["found"] == base + row["won"] - row["lost"])
                require(
                    max(row["current"], row["found"])
                    <= row["possible"]
                    <= result["pooled_oracle"]
                )
                require(row["reads"] <= blocks * 4 and row["max_reads"] <= 20)
                require(
                    row["zero"] <= row["fewer"] and row["more"] + row["fewer"] <= blocks
                )
                require(row["better"] + row["worse"] <= blocks)
                require(
                    row["last"] <= min(row["found"], result["final_quarter"])
                    and row["early"] <= row["found"]
                )
                require(
                    row["discarded"] <= row["signals"] <= 20 * blocks
                    and row["wrong"] == 0
                )
                if rule != "pool":
                    require(
                        row["reads"] == blocks * 4
                        and row["max_reads"] == 4
                        and row["possible"] <= result["oracle"]
                    )
                if not mode:
                    require(row["hint_bytes"] == row["signals"] == 0)
                else:
                    require(
                        row["signals"] == result["arms"]["bell"]["signals"]
                        and row["hint_bytes"] >= row["signals"] * 2
                    )
            require(
                result["arms"]["pool_range"]["early"]
                == result["arms"]["pool_range"]["found"]
            )
        ref = panel["results"]["all"]
        if name in previous:
            out = previous[name]["intervals"]["5"]
            row = ref["arms"]["periodic"]
            require(
                (
                    ref["episodes"],
                    row["possible"],
                    row["found"],
                    row["current"],
                    row["reads"],
                )
                == tuple(
                    out[k]
                    for k in ("episodes", "ceiling", "shared", "current_only", "reads")
                )
            )
        if name == "feb":
            require(ref["arms"]["trained"]["possible"] == doc["training_hits"])


def read():
    raw = FILE.read_bytes()
    data = json.loads(raw, object_pairs_hook=unique)
    require(q.digest(raw) == PIN and raw == q.canonical(data))
    check(data)
    return data


def verdict(doc):
    rows = totals(doc)["arms"]
    base = min(rows[k]["missed"] for k in ("periodic", "trained"))
    new = rows["pool_range"]["missed"]
    return {
        "baseline": base,
        "missed": new,
        "ten": bool(base and new * 10 <= base),
        "hundred": bool(base and new * 100 <= base),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    saved = read()
    if parser.parse_args().replay:
        require(measure() == saved)
    print(verdict(saved))
