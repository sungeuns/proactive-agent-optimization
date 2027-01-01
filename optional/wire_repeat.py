"""Compare per-call ZIP startup, unpacked startup and an already loaded agent."""

import argparse
import hashlib
import json
from statistics import median

from tools.sale_times import require

from . import wire_check as audit

lab = audit.lab
RESULT = audit.RESULT.with_name("wire-repeat.json")


def record(case):
    require(case in lab.FOLLOWUP)
    return json.loads((lab.RAW / ("wire-repeat-" + case + ".json")).read_bytes())


def slices(source, timing, saved):
    lane = source["calls"]
    first = timing["first_ms"]
    (notice,) = [r for r in lane if r["op"] == "notice"]
    public = source["checks"][-1]["public"][0]
    require(len(source["checks"][-1]["private"]) == 3)
    q = source["checks"][-1]["at"] - timing["second_ms"]
    start = q + saved
    p = public[0]
    require(start <= notice["before"] <= notice["completed"] <= p)
    stamps = (
        start,
        notice["before"],
        notice["completed"],
        q + timing["dispatch_ms"],
        p,
        q + timing["checked_ms"],
        q + timing["sent_ms"],
        q + first,
    )
    require(tuple(sorted(stamps)) == stamps)
    fields = ("handoff", "notice", "timer", "prepare", "https", "confirm", "display")
    spans = {k: b - a for k, a, b in zip(fields, stamps[:-1], stamps[1:], strict=True)}
    require(sum(spans.values()) == first - saved)
    return spans | {
        "before_http": p - start,
        "after_http": q + first - p,
        "total": first - saved,
    }


def compare(data):
    total = {}
    for m in lab.REPEAT:
        rows = [v["methods"][m] for v in data.values()]
        total[m] = {
            k: sum(r[k] for r in rows) for k in ("hit", "http", "carts", "bytes")
        }
    common = [
        k
        for k, v in data.items()
        if v["eligible"] and all(r["hit"] for r in v["methods"].values())
    ]
    require(common)
    pairs = {}
    for k in common:
        t = data[k]
        raw = record(k)
        pairs[k] = {
            m: slices(raw["lanes"][m], r, t["saved_ms"])
            for m, r in t["methods"].items()
        }
    medians = {
        m: {f: median(p[m][f] for p in pairs.values()) for f in pairs[common[0]][m]}
        for m in lab.REPEAT
    }
    relative = {}
    for m in lab.REPEAT[:-1]:

        def vs(metric, m=m):
            diffs = [v[m][metric] - v["warm"][metric] for v in pairs.values()]
            base = sum(v[m][metric] for v in pairs.values())
            hot = sum(v["warm"][metric] for v in pairs.values())
            return {
                "sum": base,
                "warm_sum": hot,
                "ratio_of_sums": round(base / hot, 4) if hot else None,
                "median_saved": median(diffs),
                "faster": sum(x > 0 for x in diffs),
            }

        relative[m] = {f: vs(f) for f in ("total", "before_http", "after_http")}
    return {
        "totals": total,
        "common": common,
        "stages_ms": pairs,
        "medians_ms": medians,
        "against_warm": relative,
    }


def report():
    measurements = {k: record(k) for k in lab.FOLLOWUP}
    cases = {k: audit.verify(k, row, repeat=True) for k, row in measurements.items()}
    for num, k in enumerate(lab.FOLLOWUP):
        offset = num % len(lab.REPEAT)
        require(
            tuple(measurements[k]["lanes"]) == lab.REPEAT[offset:] + lab.REPEAT[:offset]
        )
    return {
        "kit": hashlib.sha256(lab.kit.package()).hexdigest(),
        "cases": cases,
        **compare(cases),
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--write", action="store_true")
    data = report()
    if cli.parse_args().write:
        RESULT.write_text(json.dumps(data, indent=2) + "\n")
    require(data == json.loads(RESULT.read_bytes()))
    print(data["totals"], data["medians_ms"], data["against_warm"])
