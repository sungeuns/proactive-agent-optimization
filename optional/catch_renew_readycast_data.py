"""Replay observed competing prices. Do not infer receipt, display or purchase."""

import argparse
import csv
import json
import re
from bisect import bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from decimal import ROUND_CEILING
from hashlib import sha256
from itertools import accumulate
from multiprocessing import get_context
from pathlib import Path

from . import catch_network as net
from . import catch_signal_history as signal

ROOT = net.ROOT
OUT = ROOT / "results/measured/catch-renew-readycast-data.json"
PLAN = ROOT / "research/catch-renew-readycast-data-plan.ko.md"
PIN = "3facded64a35fa30f82a97597615575984522e8057fa6c061ef61e6f9998155d"
MONTHS = ("2024-03", "2024-09", "2025-11")
MARKETS = ("zone", "region", "flexible")
WAKES = (1, 1000, 10000, 60000, 900000)
LOCAL = (10, 50, 100, 300, 600)
CLOCKS = ("immediate", "minute")
WIDTHS = (64, 0)
BANDS = ("lt5", "lt60", "lt900", "long")
CLIP = 908


def check(ok):
    if not ok:
        raise ValueError("inconsistent processing evidence")


def digest(data):
    return sha256(data).hexdigest()


def encode(obj):
    return json.dumps(obj, separators=(",", ":"), sort_keys=True).encode()


def delays(folder):
    file = folder / net.RAW.name
    check(digest(file.read_bytes()) == net.RAW_SHA)
    with file.open("r", encoding="ascii", newline="") as h:
        raw = [net.sample(r) for r in csv.DictReader(h) if r["protocol"] == "HTTPS"]
    values = sorted(
        int(ms.to_integral_value(rounding=ROUND_CEILING))
        for ms in raw
        if ms is not None
    )
    check(max(values) < (CLIP - 902) * 1000)
    return values, {
        "rows": len(raw),
        "timed": len(values),
        "unconfirmed": len(raw) - len(values),
        "min": values[0],
        "max": values[-1],
        "p50": values[(len(values) - 1) // 2],
        "p95": values[(len(values) * 95 - 1) // 100],
    }


def open_prices(folder, month):
    from compression import zstd

    file = folder / "spot" / (month + ".tsv.zst")
    check(digest(file.read_bytes()) == signal.MONTHS[month][1])
    records = defaultdict(dict)
    conflicts = set()
    audit = Counter(selected=0, duplicate=0, offMinute=0)
    with zstd.open(file, "rb") as h:
        for i, line in enumerate(h, 1):
            if (
                not line.startswith((b"apne2-az", b"euc1-az", b"use1-az"))
                or b"\tLinux/UNIX\t" not in line
            ):
                continue
            if line.rstrip().endswith(b"Z"):
                line = line.rstrip()[:-1] + b"+00:00"
            key, t, p = signal.spot.point(line, month)
            if not re.fullmatch(r"(apne2|euc1|use1)-az[0-9]+", key[0]):
                continue
            audit["selected"] += 1
            audit["offMinute"] += bool(t % 60)
            series = records[key]
            if t in series:
                if series[t] != p:
                    conflicts.add(key)
                else:
                    audit["duplicate"] += 1
            series[t] = p
    usable = {
        k: sorted(seq.items())
        for k, seq in records.items()
        if 0 in seq and k not in conflicts
    }
    audit.update(
        rows=i,
        products=len(records),
        usable=len(usable),
        conflict=len(conflicts),
        missingSeed=len(records) - len(conflicts) - len(usable),
    )
    return usable, audit


def low(series):
    """Update all areas for a timestamp before taking the minimum."""
    check(series and all(seq and seq[0][0] == 0 for seq in series))
    if len(series) == 1:
        return [
            (t, v)
            for j, (t, v) in enumerate(series[0])
            if not j or series[0][j - 1][1] != v
        ]
    prices = [seq[0][1] for seq in series]
    changes = sorted((t, j, v) for j, seq in enumerate(series) for t, v in seq[1:])
    result = [(0, min(prices))]
    for i, (t, j, v) in enumerate(changes):
        prices[j] = v
        if i + 1 == len(changes) or changes[i + 1][0] != t:
            p = min(prices)
            if p != result[-1][1]:
                result.append((t, p))
    return result


def markets(records, name):
    grouped = defaultdict(list)
    for (area, kind), seq in sorted(records.items()):
        region = area.split("-")[0]
        group = area if name == "zone" else region if name == "region" else "all"
        grouped[group, kind].append((region, seq))
    for key, series in grouped.items():
        if name == "region" and len(series) < 2:
            continue
        if name == "flexible" and len({region for region, _ in series}) < 2:
            continue
        yield key, low([seq for _, seq in series])


def summarize(seq, audit, hist, pressure=None):
    audit["series"] += 1
    audit["changes"] += len(seq) - 1
    for i, (t, p) in enumerate(seq[1:], 1):
        old = seq[i - 1][1]
        end = seq[i + 1][0] if i + 1 < len(seq) else 0
        drop = p < old
        if drop and not end:
            audit["censored"] += 1
        if drop and end:
            span = end - t
            check(span > 0)
            audit["events"] += 1
            hist["any"][min(CLIP, span)] += 1
            if p * 100 <= old * 99:
                hist["one"][min(CLIP, span)] += 1
        if pressure is not None:
            pressure.append((t, end, drop and end != 0))


class Network:
    def __init__(self, values):
        self.values = sorted(values)
        self.sums = list(accumulate(self.values, initial=0))

    def hits(self, span_ms, period, local):
        """Count all integer wake offsets satisfying wake + network + local < span."""
        limit = span_ms - local
        full = bisect_right(self.values, limit - period)
        nonzero = bisect_right(self.values, limit)
        return (
            full * period
            + (nonzero - full) * limit
            - self.sums[nonzero]
            + self.sums[full]
        )


def band(seconds):
    return BANDS[sum(seconds >= k for k in (5, 60, 900))]


def opportunities(hist, values):
    network = Network(values)
    result = {}
    for label in BANDS:
        part = [(s, n) for s, n in hist.items() if band(s) == label]

        def hits(p, t, bias=0, part=part):
            return sum(n * network.hits(s * 1000 + bias, p, t) for s, n in part)

        result[label] = {
            "n": sum(n for _, n in part),
            "hits": {str(p): [hits(p, t) for t in LOCAL] for p in WAKES},
            "earlier": [hits(1, t, -999) for t in LOCAL],
            "later": [hits(1, t, 999) for t in LOCAL],
        }
    return result


def describe(records, name, values):
    audit = Counter(series=0, changes=0, events=0, censored=0)
    hist = {"any": Counter(), "one": Counter()}
    grouped = defaultdict(list)
    for (region, kind), seq in markets(records, name):
        jobs = [] if name == "region" else None
        summarize(seq, audit, hist, jobs)
        if jobs is not None:
            grouped[region].append((digest(f"{region}/{kind}".encode()), jobs))
    out = {"audit": audit}
    for label, h in hist.items():
        out[label] = opportunities(h, values)
    if grouped:
        out["queue"] = queues(grouped)
    return out


def market(folder, month, values):
    records, audit = open_prices(folder, month)
    return {
        "audit": audit,
        **{name: describe(records, name, values) for name in MARKETS},
    }


METHODS = ("repeat8", "repeat64", "once", "batch", "skip")
QUEUE_MS = (10, 100, 600)
TTLS = (100, 250, 500, 3000)
FRESH = 3000


def calendar(clock, at):
    delivered = at + 500
    return delivered if clock == "immediate" else (delivered + 59999) // 60000 * 60000


def schedule(rows, clock):
    """Ordered by publication second, then public board and position."""
    result = []
    previous = None
    for t, rank, end, active in rows:
        at = t * 1000
        key = t, rank // 64
        result.append(
            (at, calendar(clock, at), key != previous, end * 1000 if active else 0)
        )
        previous = key
    return result


def run_queue(jobs, method, cost):
    repeat = 8 if method == "repeat8" else 64 if method == "repeat64" else 1
    bundle = method in ("batch", "skip")
    skip = method == "skip"
    ready = calls = price = timely = lost = waiting = busy = done = max_delay = 0
    for at, arrival, first, end in jobs:
        if first or not bundle:
            start = max(ready, arrival)
            done = start + cost
            if skip and done >= at + FRESH:
                done = 0
            else:
                calls += repeat
                ready = start + cost * repeat
                max_delay = max(max_delay, ready - at)
        if end:
            if done and done < end:
                price += 1
            if done and done < min(end, at + FRESH):
                timely += 1
            elif arrival >= min(end, at + FRESH):
                lost += 1
            elif arrival + cost >= min(end, at + FRESH):
                busy += 1
            else:
                waiting += 1
    return {
        "calls": calls,
        "price": price,
        "fresh": timely,
        "wake": lost,
        "service": busy,
        "wait": waiting,
        "maxLag": max_delay,
    }


def refresh(rows, cost):
    pending = defaultdict(list)
    for t, rank, end, active in rows:
        group = pending[calendar("minute", t * 1000), rank // 64]
        if active:
            group.append((t * 1000, end * 1000))
    free = valid = original = minute = 0
    check(500 + cost < FRESH)
    for (awake, _), events in sorted(pending.items()):
        free = max(awake, free) + 500 + cost
        for at, end in events:
            if free < end:
                valid += 1
                original += free - at < FRESH
                minute += free - at < 60000
    return {
        "calls": len(pending),
        "valid": valid,
        "original": original,
        "minute": minute,
    }


def queues(grouped):
    result = {}
    for width in WIDTHS:
        table = {
            clock: {
                method: {str(cost): Counter() for cost in QUEUE_MS}
                for method in METHODS
            }
            for clock in CLOCKS
        }
        table["refresh"] = {str(c): Counter() for c in QUEUE_MS}
        stats = Counter(
            lines=0, items=0, rows=0, active=0, bursts=0, concurrent=0, frames=0, peak=0
        )
        for items in grouped.values():
            ranked = sorted(items)
            size = width or len(ranked)
            for i in range(0, len(ranked), size):
                rows = sorted(
                    (t, j, end, active)
                    for j, (_, jobs) in enumerate(ranked[i : i + size])
                    for t, end, active in jobs
                )
                if not rows:
                    continue
                for c in QUEUE_MS:
                    table["refresh"][str(c)].update(refresh(rows, c))
                arrivals = Counter(t for t, _, _, _ in rows)
                stats.update(
                    lines=1,
                    items=min(size, len(ranked) - i),
                    rows=len(rows),
                    active=sum(r[3] for r in rows),
                    bursts=sum(v > 1 for v in arrivals.values()),
                    concurrent=sum(v for v in arrivals.values() if v > 1),
                )
                stats["peak"] = max(stats["peak"], max(arrivals.values()))
                for clock in CLOCKS:
                    jobs = schedule(rows, clock)
                    if clock == "immediate":
                        stats["frames"] += sum(r[2] for r in jobs)
                    for method in METHODS:
                        for cost in QUEUE_MS:
                            measures = run_queue(jobs, method, cost)
                            store = table[clock][method][str(cost)]
                            peak = max(store["maxLag"], measures["maxLag"])
                            store.update(measures)
                            store["maxLag"] = peak
        result[str(width) if width else "region"] = {"audit": stats, **table}
    return result


def budget(values):
    measured = Network(values)
    return {
        str(ttl): {str(p): [measured.hits(ttl, p, t) for t in LOCAL] for p in WAKES}
        for ttl in TTLS
    }


def sources():
    text = Path(__file__).read_bytes()
    tag = f'PIN = "{PIN}"'.encode()
    check(text.count(tag) == 1)
    return {
        "script": digest(text.replace(tag, b"PIN = " + b'""')),
        "plan": digest(PLAN.read_bytes()),
        "extension": digest(
            PLAN.with_name("catch-renew-readycast-data-extension.ko.md").read_bytes()
        ),
        "prices": {
            "source": "https://zenodo.org/records/18249626",
            "supplement": "https://github.com/ExpSecLab/aws-spot-price-history/tree/99042f7b01c979f36cc5cbbb07ed522952693cdd/prices/2024",
            "credit": "Eric Pauley, AWS Spot Price History, CC BY 4.0",
            "files": {month: signal.MONTHS[month][1] for month in MONTHS},
            "changes": "Linux/UNIX quotes, regional minima, arrival, expiry, fan-out and host queue simulation.",
        },
        "network": {
            "source": "https://zenodo.org/records/1287752",
            "credit": "Fehmi Ben Abdesslem, Henrik Abrahamsson, Bengt Ahlgren, MONROE, CC BY 4.0",
            "sha256": net.RAW_SHA,
            "changes": "Ceil observed HTTPS upload times to ms and combine independently with hypothetical device wake phases.",
        },
        "readers": {
            m.__name__: digest(Path(m.__file__).read_bytes())
            for m in (net, signal, signal.spot)
        },
        "conditions": {
            "localMs": list(LOCAL),
            "periodMs": list(WAKES),
            "queueServiceMs": list(QUEUE_MS),
            "deliveryMs": 500,
            "freshMs": FRESH,
        },
    }


def raw(folder):
    values, desc = delays(folder)
    with ProcessPoolExecutor(max_workers=3, mp_context=get_context("spawn")) as pool:
        jobs = {m: pool.submit(market, folder, m, values) for m in MONTHS}
        return {
            "sources": sources(),
            "network": desc,
            "ideal": budget([0]),
            "measured": budget(values),
            "months": {m: j.result() for m, j in jobs.items()},
        }


def check_budget(grid, n):
    previous = None
    check(set(grid) == set(map(str, WAKES)))
    for period in WAKES:
        row = grid[str(period)]
        check(len(row) == len(LOCAL) and all(type(x) is int for x in row))
        check(row == sorted(row, reverse=True) and 0 <= row[-1] <= row[0] <= n * period)
        if previous:
            oldp, old = previous
            check(all(x * oldp <= y * period for x, y in zip(row, old)))
        previous = period, row


def verify_queue(scope, meta):
    q = scope["audit"]
    check(q["rows"] == meta["changes"] and q["active"] == meta["events"])
    check(0 < q["frames"] <= q["rows"] and 0 < q["items"] <= meta["series"])
    check(q["bursts"] * 2 <= q["concurrent"] <= q["rows"] and q["peak"] <= q["items"])
    for clock in CLOCKS:
        reference = scope[clock]["once"]["10"]
        for method in METHODS:
            for cost in QUEUE_MS:
                r = scope[clock][method][str(cost)]
                check(all(type(v) is int and v >= 0 for v in r.values()))
                check(
                    sum(r[key] for key in ("fresh", "wake", "service", "wait"))
                    == q["active"]
                )
                check(r["fresh"] <= r["price"] <= q["active"])
                check(r["wake"] == reference["wake"])
                if method == "skip":
                    check(r["calls"] <= q["frames"] and r["price"] == r["fresh"])
                elif method == "batch":
                    check(r["calls"] == q["frames"])
                    check(r["fresh"] >= scope[clock]["once"][str(cost)]["fresh"])
                else:
                    check(
                        r["calls"]
                        == q["rows"] * {"once": 1, "repeat8": 8, "repeat64": 64}[method]
                    )
    for cost in QUEUE_MS:
        r = scope["refresh"][str(cost)]
        check(0 <= r["original"] <= r["minute"] <= r["valid"] <= q["active"])
        check(0 < r["calls"] <= q["frames"])


def verify(doc):
    check(doc["sources"] == sources() and set(doc["months"]) == set(MONTHS))
    n = doc["network"]["timed"]
    check(n + doc["network"]["unconfirmed"] == doc["network"]["rows"])
    for ttl in TTLS:
        check_budget(doc["measured"][str(ttl)], n)
        check_budget(doc["ideal"][str(ttl)], 1)
        for p in WAKES:
            ideal = doc["ideal"][str(ttl)][str(p)]
            check(ideal == [max(0, min(ttl - t, p)) for t in LOCAL])
            check(
                all(
                    v <= n * b for v, b in zip(doc["measured"][str(ttl)][str(p)], ideal)
                )
            )
    for month in MONTHS:
        item = doc["months"][month]
        a = item["audit"]
        check(a["selected"] <= a["rows"] and a["offMinute"] <= a["selected"])
        check(a["usable"] + a["conflict"] + a["missingSeed"] == a["products"])
        check(a["usable"] == item["zone"]["audit"]["series"])
        for name in MARKETS:
            data = item[name]
            meta = data["audit"]
            check(meta["events"] + meta["censored"] <= meta["changes"])
            check(sum(data["any"][b]["n"] for b in BANDS) == meta["events"])
            for b in BANDS:
                check(0 <= data["one"][b]["n"] <= data["any"][b]["n"])
                for kind in ("one", "any"):
                    section = data[kind][b]
                    denom = section["n"] * n
                    check_budget(section["hits"], denom)
                    check(
                        all(
                            0 <= x <= y <= z <= denom
                            for x, y, z in zip(
                                section["earlier"],
                                section["hits"]["1"],
                                section["later"],
                            )
                        )
                    )
                    if b == "long":
                        check(section["hits"]["60000"] == [denom * 60000] * len(LOCAL))
        group = item["region"]
        for queue in group["queue"].values():
            verify_queue(queue, group["audit"])
        check(
            group["queue"]["64"]["audit"]["frames"]
            == group["queue"]["region"]["audit"]["frames"]
        )


def total(doc, path):
    out = Counter()
    for month in doc["months"].values():
        row = month
        for key in path:
            row = row[key]
        out.update(row)
    return out


def read():
    raw_bytes = OUT.read_bytes()
    check(digest(raw_bytes) == PIN)
    doc = json.loads(raw_bytes)
    verify(doc)
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", action="store_true")
    parser.add_argument("--archives", type=Path, default=ROOT / "artifacts")
    args = parser.parse_args()
    doc = read()
    if args.raw:
        check(raw(args.archives) == doc)
    for name in MARKETS:
        events = total(doc, [name, "audit"])["events"]
        short = sum(
            month[name]["any"][b]["n"]
            for month in doc["months"].values()
            for b in BANDS[:2]
        )
        print(name, events, "observed drops,", short, "lasting under one minute")
    print(
        "3s, immediate wake, successful delay samples at",
        LOCAL,
        "ms",
        doc["measured"]["3000"]["1"],
        "of",
        doc["network"]["timed"],
    )


if __name__ == "__main__":
    main()
