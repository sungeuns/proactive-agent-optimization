"""Exploratory clock budget. Count rechecks, not buyers, notifications or page views."""

import json
import random
import statistics
import subprocess
import sys
from bisect import bisect_right

from . import catch_renew_rulefeed as m
from . import catch_renew_rulefeed_exports as exports
from .catch_renew_dispatch import need

NOW = 1956441600000
ZERO = 1956528000000
HOUR = 3600
HOURS = 120
STOP = HOUR * HOURS
SCRIPT = """
const fs=require('node:fs'), core=require(process.argv[1]);
const {texts,product,repeats}=JSON.parse(fs.readFileSync(0,"utf8"));
const opts={product,count:2,offset:540,times:JSON.parse(process.argv[2])};
const run=()=>core.prepare(texts,opts,true);
const first=run(),times=[];
if(repeats) {
  for(let i=0;i<20;i++)run();
  for(let i=0;i<101;i++){
    const start=process.hrtime.bigint();
    const output=run();
    times.push(Number(process.hrtime.bigint()-start));
    if(output!==first)throw Error('unstable');
  }
}
process.stdout.write(JSON.stringify({first,times}));
"""


def generate(data, names, measure=False):
    times = [NOW + i * 3600000 for i in range(len(names))]
    payload = {
        "texts": [data[k] for k in names],
        "product": data["product"],
        "repeats": measure,
    }
    raw = subprocess.check_output(
        ["node", "-e", SCRIPT, str(m.ENGINE), json.dumps(times)],
        input=json.dumps(payload).encode(),
        timeout=30,
    )
    result = json.loads(raw)
    return result["first"].encode(), sorted(result["times"])


def follow(raw):
    """Use actual next-wake decisions. Time progresses only when a timer fires."""
    plan = m.bridge.Schedule("Item")
    for packet in map(json.loads, raw.splitlines()):
        status = plan.apply(**packet)
        need(status["active"] == 0 and not status["recheck"])
    ticks = []
    while status["next"] is not None:
        t = status["next"]
        need(t > plan.now and (t - ZERO) % 1000 == 0)
        ticks.append((t - ZERO) // 1000)
        status = plan.apply(t, [])
        need(status["recheck"] and status["active"] == len(ticks) % 2)
    return ticks


def source_ticks(data):
    return sorted(
        value
        for row in exports.rows(data["large"]).values()
        if row["enabled"] == "1"
        for value in (
            int(row["date_from"]) - data["offset"] - ZERO // 1000,
            int(row["date_to"]) - data["offset"] - ZERO // 1000 + 1,
        )
    )


def probe(ticks, reads):
    """Fresh status only. A skipped interval cannot generate a correct exit."""
    previous = 0
    latencies = [STOP] * len(ticks)
    for t in reads:
        i = bisect_right(ticks, t)
        current = i % 2
        if current != previous:
            latencies[i - 1] = t - ticks[i - 1]
        previous = current
    return latencies


def pairs(delays, limit=60):
    return sum(
        max(a, b) < limit for a, b in zip(delays[::2], delays[1::2], strict=True)
    )


def learn(ticks, phase):
    """Observe 2 hours once a minute. Only extrapolate a repeated pair of observations."""
    reads = list(range(phase, 2 * HOUR, 60))
    prev = 0
    switches = []
    for t in reads:
        active = bisect_right(ticks, t) % 2
        if active != prev:
            switches.append(t)
        prev = active
    if len(switches) != 4 or switches[2:] != [v + HOUR for v in switches[:2]]:
        return list(range(phase, STOP, 60))
    return reads + [h * HOUR + t for h in range(2, HOURS) for t in switches[:2]]


def quick(ticks, phase):
    """Trust a single observed cycle as soon as the second entry occurs."""
    reads = []
    switches = []
    for t in range(phase, STOP, 60):
        reads.append(t)
        if bisect_right(ticks, t) % 2 != len(switches) % 2:
            switches.append(t)
        if len(switches) == 3:
            a, b, c = switches
            period = c - a
            reads.append(c + b - a)
            reads.extend(
                v
                for start in range(c + period, STOP, period)
                for v in (start, start + b - a)
                if v < STOP
            )
            break
    return [r for r in reads if r < STOP]


def search(ticks, phase, confirmed=None):
    """Strong prior: exactly one sale of known duration per hour, at most 45 min late."""
    reads = []
    for h in range(HOURS):
        if confirmed is not None and h in confirmed:
            reads.extend(confirmed[h])
            continue
        for minute in range(46):
            t = h * HOUR + minute * 60 + phase
            reads.append(t)
            if bisect_right(ticks, t) % 2:
                reads.append(t + 601)
                break
    return reads


def timetable(raw):
    stats = {}
    for step in (60, 300, 600):
        scores = [probe(raw, range(p, STOP, step)) for p in range(step)]
        stats[step] = {"reads": STOP // step, "limits": {}}
        for limit in (60, 300, 600):
            results = [pairs(l, limit) for l in scores]
            stats[step]["limits"][limit] = [
                min(results),
                statistics.mean(results),
                max(results),
                results.count(HOURS),
            ]
    learned = [learn(raw, p) for p in range(60)]
    need(all(len(x) == 356 and pairs(probe(raw, x)) == 120 for x in learned))
    for p in range(60):
        early = quick(raw, p)
        need(len(early) == 298 and pairs(probe(raw, early)) == 120)
        need(search(raw, p) == [t + p for t in raw])
    return stats


def shifts(ticks, seed):
    rng = random.Random(seed)
    return [
        t + delta
        for i in range(0, len(ticks), 2)
        for delta in [0 if i < 4 else rng.randrange(46) * 60]
        for t in ticks[i : i + 2]
    ]


def stress(ticks):
    results = {}
    counts = []
    for seed in range(100):
        truth = shifts(ticks, seed)
        scans = search(truth, 1)
        counts.append(len(scans))
        need(pairs(probe(truth, scans)) == HOURS)
        for name, reads in [
            ("scan", scans),
            ("quick", quick(truth, 1)),
            ("stale", ticks),
            ("learn", learn(truth, 1)),
            ("minute", range(1, STOP, 60)),
            ("fresh", truth),
        ]:
            results.setdefault(name, []).append(pairs(probe(truth, reads)))
    results["scan_reads"] = counts
    return {k: [min(v), statistics.mean(v), max(v)] for k, v in results.items()}


def gaps(ticks):
    """Additional sensitivity analysis. A missing full hourly copy is observable."""
    results = {}
    for missing in (0, 1, 3, 6, 12, 30, 60, 120):
        cols = [[], [], [], []]
        for seed in range(100):
            truth = shifts(ticks, seed)
            order = list(range(HOURS))
            random.Random(1000 + seed).shuffle(order)
            gaps = set(order[:missing])
            fresh = {h: truth[2 * h : 2 * h + 2] for h in range(HOURS) if h not in gaps}
            stale = [
                t for h in range(HOURS) for t in fresh.get(h, ticks[2 * h : 2 * h + 2])
            ]
            reads = search(truth, 1, fresh)
            need(pairs(probe(truth, reads)) == HOURS)
            need(reads == sorted(set(reads)))
            for acc, v in zip(
                cols,
                (
                    pairs(probe(truth, stale)),
                    len(reads),
                    len(reads) <= 720,
                    len(reads) + HOURS <= 720,
                ),
                strict=True,
            ):
                acc.append(v)
        results[missing] = [
            statistics.mean(cols[0]),
            statistics.mean(cols[1]),
            sum(cols[2]),
            sum(cols[3]),
        ]
    return results


def evaluate(measure=False):
    data = exports.frozen()
    raw, times = generate(data, ["large"], measure)
    rows = json.loads(raw)["updates"]
    paragraphs = [m.fb.markup(r) for r in rows]
    need([m.fb.read(s) for s in paragraphs] == rows)
    ticks = follow(raw)
    need(
        ticks
        == source_ticks(data)
        == [i * HOUR + k for i in range(HOURS) for k in [0, 601]]
    )
    need(pairs(probe(ticks, ticks)) == HOURS)
    result = {
        "csv": len(data["large"].encode()),
        "jsonl": len(raw),
        "paragraph_bytes_only": len("".join(paragraphs).encode()),
        "exact_reads": len(ticks),
        "learned_reads": len(learn(ticks, 1)),
        "early_reads": len(quick(ticks, 1)),
        "fixed": timetable(ticks),
        "moves": stress(ticks),
        "gaps": gaps(ticks),
    }
    if measure:
        result["node_ns_p50_p95"] = [times[50], times[95]]
    return result


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--measure"]))
    print(json.dumps(evaluate(bool(sys.argv[1:]))))
