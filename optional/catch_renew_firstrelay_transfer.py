"""Audit the generated stock and price trajectories and the shipping codec's response costs."""

import argparse
import json
from hashlib import sha256

from . import catch_renew_firstrelay_transfer_source as source

need = source.need
OUT = source.ROOT / "results/catch-renew-firstrelay-transfer.json"
RAW = OUT.with_name("catch-renew-firstrelay-transfer-raw.json")
PIN = "55b5377c69e21c7cc3534fc2ded2da44be24fce0c5bf95ef8d74ab39f22d92e7"


def frozen():
    content = RAW.read_bytes()
    need(sha256(content).hexdigest() == PIN)
    return json.loads(content)


def totals(rows, spans):
    need(len(rows) == len(spans))
    for r, n in zip(rows, spans, strict=True):
        need(set(r) == set(source.COST) | {"vectors"})
        need(all(type(x) is int for x in r.values()))
        need(all(0 < r[k] <= source.relay.MAX for k in source.COST))
        need(0 <= r["vectors"] <= n)
        if r["vectors"] == 0:
            need(r["auto"] == r["changes"])
        if r["vectors"] == n:
            need(r["auto"] == r["dense"])
    cost = {k: sum(r[k] for r in rows) for k in source.COST}
    best = sum(min(r[k] for k in source.POLICIES) for r in rows)
    return {
        "bytes": cost,
        "vectors": sum(r["vectors"] for r in rows),
        "responses": len(rows),
        "minimumByBatch": best,
        "autoExtra": cost["auto"] - best,
        "relativeToAuto": {
            k: round(v / cost["auto"], 5) for k, v in cost.items() if k != "auto"
        },
    }


def case(spec, result):
    count, ticks, mode, rate = spec
    counts = result["events"]
    need(all(type(v) is int and v > 0 for v in counts.values()))
    need(counts["first"] + counts.get("new", 0) == count)
    need(counts["first"] == (count // ticks if mode == "growth" else count))
    need(set(counts) <= {"first", "new", "price", "out", "missing"})
    expected = sum(
        ((count * i // ticks) if mode == "growth" else count) * rate // 100
        for i in range(1, ticks)
    )
    need(sum(counts.values()) == expected + count)
    if mode == "price":
        need(counts["price"] == expected)
    choices = result["decisions"]
    need(set(choices) == set(source.SHARES))
    need(all(type(x) is int for x in choices.values()))
    need(0 <= choices["1"] <= choices["10"] <= choices["100"] <= count)
    need(
        choices["1"] <= (count + 99) // 100
        and choices["10"] <= 10 * ((count + 99) // 100)
    )
    runs = result["runs"]
    spans = {"cold": [ticks]}
    if ticks < 128:
        spans.update({"each": [1] * ticks, "return": [1, ticks - 1]})
        need(runs["each"][0] == runs["return"][0])
    need(set(runs) == set(spans))
    summary = {k: totals(runs[k], v) for k, v in spans.items()}
    need(type(result["html"]) is int and result["html"] > 0)
    return {
        "inputs": list(spec),
        "changes": counts,
        "decisions": choices,
        "htmlGzip": result["html"],
        "htmlOverColdAuto": round(result["html"] / summary["cold"]["bytes"]["auto"], 5),
        "modes": summary,
    }


def summarize(raw):
    need(raw["sources"] == source.pins())
    need(set(raw["cases"]) == set(source.SCENARIOS))
    data = {
        name: case(spec, raw["cases"][name]) for name, spec in source.SCENARIOS.items()
    }
    return {
        "pin": PIN,
        "zlib": raw["zlib"],
        "cases": data,
        "scope": "Synthetic public histories. Measured compressed bodies, not HTTP traffic, cart reads, display or push.",
    }


def check():
    complete = summarize(frozen())
    need(complete == json.loads(OUT.read_bytes()))
    # Fast live check in the default suite. Exact compression may depend on zlib.
    sample = source.SCENARIOS["tiny"]
    result = case(sample, source.measure(*sample))
    reference = complete["cases"]["tiny"]
    need(
        result["changes"] == reference["changes"]
        and result["decisions"] == reference["decisions"]
    )
    return complete


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--replay", action="store_true")
    args = p.parse_args()
    result = check()
    if args.replay:
        measured = summarize(source.capture())
        for k, v in measured["cases"].items():
            reference = result["cases"][k]
            need(v["decisions"] == reference["decisions"])
            need(v["changes"] == reference["changes"])
        print("Compression reproduced byte counts:", result == measured)
        result = measured
    print(
        "FirstRelay gzip",
        result["zlib"],
        "cold history: html full packet auto dense changes",
    )
    for name, record in result["cases"].items():
        cost = record["modes"]["cold"]["bytes"]
        print(name, record["htmlGzip"], *(cost[k] for k in source.COST[:5]))


if __name__ == "__main__":
    main()
