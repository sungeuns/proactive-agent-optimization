"""Independent millisecond phase ceilings from two immutable local Woo runs."""

import json
import sys
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import pairwise
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/catch-renew-dropline-phase.json"
PINS = {
    "main": "dc5a77905dc5ebe7d33e437c606b2da5a0cc71f431577fb5db385a104f644954",
    "stress": "23ba8cb9e154a7cc629d6d692aaa369e88763839bd520858bf6f6e37039bf517",
}
PIN = "51e3232c836991e7750b550d04f09cc58f74c07ceb3c4dd08151a7f6db2d5964"
LAGS = (0, 100, 200, 250, 300)


def need(x):
    if not x:
        raise ValueError("phase replay invariant failed")


def intervals(data):
    """Never join across an ongoing write, even for a further discount."""
    fs = data["frames"]
    need(
        data["cap"] == 110000 and fs[0]["amount"] > 110000 and fs[-1]["amount"] > 110000
    )
    ranges = {}
    entry = None
    for a, b in pairwise(fs):
        need(a["end"] <= b["begin"] and b["rev"] == a["rev"] + 1)
        if a["amount"] > 110000:
            entry = None
        else:
            if entry is None:
                entry = a["rev"]
            ranges[a["rev"]] = (entry, a["end"], b["begin"], a["amount"])
    return ranges


def phase_counts(rows, origin, den, k, lag):
    """Ticks are origin+floor((phase+i*den)/k), 0 <= phase < den."""
    step = Counter({0: 0, den: 0})
    pieces = defaultdict(list)
    for entry, start, end, _ in rows:
        need(start >= origin and start <= end and k > 0 and den > 0 and lag >= 0)
        width = (end - start - lag) * k
        if width <= 0:
            continue
        left = ((start - origin) * k) % den
        right = left + min(width, den)
        pieces[entry].append((left, min(right, den)))
        if right > den:
            pieces[entry].append((0, right - den))
    for parts in pieces.values():
        finish = 0
        for a, b in sorted(parts):
            a = max(a, finish)
            if a < b:
                step[a] += 1
                step[b] -= 1
                finish = b
    return step


def stats(step):
    points = sorted(step)
    total = 0
    hist = Counter()
    first = {}
    for a, b in pairwise(points):
        total += step[a]
        hist[total] += b - a
        first.setdefault(total, a)
    return {
        "min": min(hist),
        "max": max(hist),
        "argmax": first[max(hist)],
        "weighted": sum(k * v for k, v in hist.items()),
        "phases": sum(hist.values()),
        "hist": {str(k): v for k, v in hist.items()},
    }


def latest(data, rows, period, lag):
    """Remember only the previous sampled price. Skip ticks in an open write."""
    fs = data["frames"]
    origin = data["clock"]
    edges = {0, period}
    for a, b in pairwise(fs):
        for t in (a["end"], b["begin"], max(a["end"], b["begin"] - lag)):
            edges.add((t - origin) % period)
    step = Counter({period: 0})
    previous = 0
    for offset in sorted(edges)[:-1]:
        t = origin + offset
        before = fs[0]["amount"]
        seen = set()
        for a, b in pairwise(fs):
            if t < a["end"]:
                t += ((a["end"] - t + period - 1) // period) * period
            if t >= b["begin"]:
                continue
            if before > data["cap"] >= a["amount"] and t + lag < b["begin"]:
                seen.add(rows[a["rev"]][0])
            before = a["amount"]
        step[offset] = len(seen) - previous
        previous = len(seen)
    return stats(step)


def split(rows, start, period, lag):
    ids = sorted({r[0] for r in rows})
    train = set(ids[: len(ids) // 2])
    steps = [
        phase_counts(
            [r for r in rows if (r[0] in train) == part], start, period, 1, lag
        )
        for part in (True, False)
    ]
    offset = stats(steps[0])["argmax"]
    return {
        "trained": offset,
        "testHits": sum(n for t, n in steps[1].items() if t <= offset),
        "testBest": stats(steps[1])["max"],
        "testSize": len(ids) - len(train),
    }


def stage(data, ranges):
    checks = defaultdict(dict)
    out = {}
    quotes = {q["id"]: q for q in data["quotes"]}
    valid = defaultdict(set)
    for r in data["checks"]:
        a = r["mode"]
        x = r["rev"]
        key, start, stop, price = ranges[x]
        q = quotes[r["id"]]
        need(q["rev"] == x and q["amount"] == r["amount"])
        if a in ("notice", "html"):
            need(key == x and x not in checks[a])
            checks[a][x] = r
        keep = out.setdefault(a, Counter())
        keep["calls"] += 1
        keep["started"] += start <= r["at"] < stop
        keep["price"] += price == q["amount"]
        keep["cart"] += price == q["amount"] and q["end"] < stop
        keep["returned"] += price == q["amount"] and r["done"] < stop
        good = (
            price == q["amount"]
            and r["latest"] == x
            and r["gate"] < stop
            and 0 <= r["gate"] - q["end"] <= 1000
        )
        keep["gate"] += good
        if r["paint"] is not None:
            need(
                r["reason"] == "shown"
                and price == r["amount"]
                and r["paint"] >= r["gate"]
            )
            if r["paint"] < stop:
                need(good)
                valid[a].add(key)
            else:
                keep["late"] += 1
        keep["hit"] = len(valid[a])
    h, n = checks["html"], checks["notice"]
    need(h.keys() == n.keys() == {r[0] for r in ranges.values()})
    pair = {"merged": sum(h[i]["id"] == n[i]["id"] for i in h)}
    for metric in ("at", "done", "gate", "paint"):
        delays = [
            n[i][metric] - h[i][metric]
            for i in h
            if n[i][metric] is not None and h[i][metric] is not None
        ]
        pair[metric] = [
            len(delays),
            min(delays),
            median(delays),
            max(delays),
            sum(v > 0 for v in delays),
        ]
    pair["different"] = []
    for i in sorted(valid["html"] ^ valid["notice"]):
        _, s, t, _ = ranges[i]
        pair["different"].append(
            {
                "rev": i,
                "duration": t - s,
                **{
                    a: [
                        None if r[k] is None else r[k] - s
                        for k in ("at", "done", "gate", "paint")
                    ]
                    for a, r in (("html", h[i]), ("notice", n[i]))
                },
            }
        )
    return out, pair


def run(data):
    ranges = intervals(data)
    start = data["clock"]
    duration = data["frames"][-1]["end"] - start
    period = data["period"]
    rows = list(ranges.values())
    modes, pair = stage(data, ranges)
    count = len({r[0] for r in rows})
    falls = sum(a["amount"] > b["amount"] for a, b in pairwise(data["frames"]))
    plans = {
        "period": (period, 1),
        "ticks": (duration, len(data["timer"])),
        "checks": (duration, count),
        "falls": (duration, falls),
        "updates": (duration, len(data["events"])),
    }
    grid = {
        name: {
            "num": n,
            "den": d,
            "stats": {
                str(lag): stats(phase_counts(rows, start, d, n, lag)) for lag in LAGS
            },
        }
        for name, (d, n) in plans.items()
    }
    real = {}
    for lag in LAGS:
        seen = set()
        for r in data["timer"]:
            if r["rev"] in ranges:
                key, begin, end, _ = ranges[r["rev"]]
                if begin <= r["read"] < end - lag:
                    seen.add(key)
        real[str(lag)] = len(seen)
    return {
        "latest": {str(lag): latest(data, ranges, period, lag) for lag in LAGS},
        "physical": count,
        "physicalMs": sum(b - a for _, a, b, _ in rows),
        "cartJobs": len(data["quotes"]),
        "duration": duration,
        "actualTimer": real,
        "paired": pair,
        "modes": modes,
        "sweep": grid,
        "transfer": {str(lag): split(rows, start, period, lag) for lag in LAGS},
    }


def capture():
    out = {}
    for name, pin in PINS.items():
        file = (
            "catch-renew-dropline" + ("-stress" if name == "stress" else "") + ".json"
        )
        raw = (ROOT / "results/measured" / file).read_bytes()
        need(sha256(raw).hexdigest() == pin)
        out[name] = run(json.loads(raw))
    return {"pins": PINS, "results": out}


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN and json.loads(raw) == capture())
    return json.loads(raw)


if __name__ == "__main__":
    need(sys.argv[1:] == [])
    for name, trial in frozen()["results"].items():
        print(name, trial["physical"], trial["actualTimer"], trial["paired"])
        for plan, g in trial["sweep"].items():
            print(
                plan,
                [
                    (s["min"], round(s["weighted"] / s["phases"], 2), s["max"])
                    for s in g["stats"].values()
                ],
            )
