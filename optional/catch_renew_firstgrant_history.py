"""Verify native price evidence and replay different simultaneous grant constraints."""

import argparse
import json
from pathlib import Path

from . import catch_renew_firstcover_history as prior
from . import catch_renew_firstgrant_history_deadline as deadline
from . import catch_renew_firstgrant_history_stream as stream
from . import catch_renew_firstgrant_history_swap as swap

match = swap.match
source = match.records
sim, need, add, ROOT = source.sim, source.need, prior.add, source.ROOT
OUT = ROOT / "results/catch-renew-firstgrant-history.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "71f0539b32e17bea06c8a38c1f34196d209fc7c57d730c6e23266051cbaced9a"


def frozen():
    need(sim.SHA(RAW) == PIN)
    return json.loads(RAW.read_bytes())


def reconcile(meta, reference, counts, totals):
    prior.shape(meta, source.bucket())
    need(meta["reasons"] == reference["truth"])
    need(sum(meta["reasons"][1:]) == sum(meta["status"].values()))
    ref = reference["next"]["1"]
    status = meta["status"]
    need(status["censored"] == reference["lost"][0])
    for key in ("ready", "unknown", "off"):
        need(status[key] == ref["sample"][key])
    for i, name in enumerate(source.RULES):
        r = meta["rules"][name]
        actual = ref["rules"]["higher" if name == "higher" else "base"]
        high = actual["outcomes"]
        ceiling = actual["methods"]["total700"]
        need(r["above"] == high["budgetOnly"] + high["overBudget"] <= status["ready"])
        need(r["paidBefore"] <= r["above"])
        policy = r["policy"]
        minimum = policy["least"]
        need(counts[i] == minimum["wins"] == minimum["coupons"])
        need(totals[i] == minimum["amount"] <= counts[i] * source.FEE)
        need(minimum["missed"] == minimum["dearer"] == 0)
        need(minimum["wins"] <= ceiling["restored"])
        if name == "before":
            need(
                minimum["wins"] == ceiling["restored"]
                and minimum["amount"] == ceiling["amount"]
            )
        for k, bucket in policy.items():
            need(bucket["wins"] + bucket["missed"] == minimum["wins"])
            need(bucket["wins"] + bucket["dearer"] <= bucket["coupons"] <= r["above"])
            need(
                bucket["coupons"] <= bucket["amount"] <= bucket["coupons"] * source.FEE
            )
            need(bucket["dearer"] <= bucket["lostShipping"] <= bucket["coupons"])
            if k != "least":
                need(bucket["coupons"] == r["above"])
    for key in ("gap", "selected"):
        a, b = (meta["rules"][m]["policy"][key] for m in ("before", "after"))
        need(a["amount"] == b["amount"] and a["wins"] >= b["wins"])


def audit(rows, ref):
    need(set(rows["sizes"]) == set(ref) == {str(k) for k in match.widths})
    counts = {w: [0] * 3 for w in match.widths}
    money = {w: [0] * 3 for w in match.widths}
    for cell in rows["requests"]:
        seen = set()
        for item in cell:
            need(
                type(item) is list
                and len(item) == 5
                and all(type(v) is int for v in item)
            )
            start, w, *costs = item
            need(
                w in match.widths
                and start >= 0
                and start % w == 0
                and (start, w) not in seen
            )
            seen.add((start, w))
            need(any(costs) and all(0 <= v <= source.FEE for v in costs))
            need(not costs[0] or 0 < costs[1] <= costs[0])
            for i, c in enumerate(costs):
                counts[w][i] += int(c > 0)
                money[w][i] += c
    for w in match.widths:
        reconcile(rows["sizes"][str(w)], ref[str(w)], counts[w], money[w])


def summarize(raw):
    need(raw["sources"] == source.pins())
    base = prior.frozen()[0]["markets"]
    need(raw["markets"].keys() == base.keys())
    formats = []
    assignment = []
    sizes = []
    disjoint = []
    splits = {}
    lines = files = 0
    for label, record in raw["markets"].items():
        baseline = base[label]
        need(record["days"] == baseline["days"]["1"])
        need(
            record["lines"] == baseline["lines"]
            and record["files"] == baseline["files"]
        )
        files += record["files"]
        lines += record["lines"]
        need(record["stores"].keys() == baseline["stores"].keys())
        for k, store in record["stores"].items():
            audit(store, baseline["stores"][k])
            sizes.append(store["sizes"])
            need(len(store["requests"]) == record["files"] - source.GAP - 1)
            sample = []
            for day, cell in enumerate(store["requests"]):
                prefix = f"{label}/{k}/{day}"
                batch, measurement = match.score(cell, prefix)
                full = measurement["percent"]["25"]
                need(full["input"]["budget"] == measurement["two"]["input"]["budget"])
                for part in measurement["common"].values():
                    need(part["input"]["budget"] == full["input"]["budget"])
                trials = {
                    str(p): swap.experiments(batch, prefix, p, p == 25)
                    for p in match.RATES
                }
                for name in ("small", "optimal"):
                    need(
                        trials["25"][name]["original"]["awards"]
                        == full["methods"][name]["awards"]
                    )
                sample.append(full)
                assignment.append(measurement)
                formats.append(trials)
                if day % (source.GAP + 2) == 0:
                    disjoint.append({"assignment": full, "rebalance": trials["25"]})
            splits[f"{label}-{k}"] = add(sample)
    need(lines == 4710986 and files == 119)
    aggregate = add(assignment)
    need(aggregate["percent"]["25"] == add(list(splits.values())))
    dimensions = add(sizes)
    summary = add(list(dimensions.values()))
    for key in source.RULES:
        inp = (
            aggregate["percent"]["25"] if key == "after" else aggregate["common"][key]
        )["input"]
        policy = summary["rules"][key]["policy"]["least"]
        need(inp["requests"] == policy["wins"] and inp["face"] == policy["amount"])
    return {
        "source": PIN,
        "match": sim.SHA(Path(match.__file__)),
        "swapSource": sim.SHA(Path(swap.__file__)),
        "followUpPlan": sim.SHA(swap.PLAN),
        "lines": lines,
        "files": files,
        "summary": summary,
        "sizes": dimensions,
        "allocation": aggregate,
        "rebalance": add(formats),
        "byStore": splits,
        "disjoint": add(disjoint),
        "scope": "Overlapping simulated watches. Listing prices and availability are historical. Arrival, budgets, shipping, available units and awards are synthetic. AUD cents. No checkout, conversion, price commitment, user attention or delivery rate observed.",
    }


def check():
    raw = frozen()
    result = summarize(raw)
    need(result == json.loads(OUT.read_bytes()))
    deadline.check(raw, stream.check(raw, result))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, metavar="ARCHIVE")
    args = parser.parse_args()
    result = check()
    if args.raw:
        need(source.capture(args.raw) == frozen())
    primary = result["allocation"]["percent"]["25"]
    print(
        "FirstGrant",
        result["files"],
        result["lines"],
        primary["input"]["requests"],
        primary["input"]["budget"],
    )
    print({k: v["awards"] for k, v in primary["methods"].items()})


if __name__ == "__main__":
    main()
