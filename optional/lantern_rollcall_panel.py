"""Offline check of observation gaps in two merchant promotion archives."""

import argparse
import json
from collections import Counter
from datetime import date
from pathlib import Path

from . import lantern_chime_history as chime

OUT = chime.OUT.with_name("lantern-rollcall-panel.json")
PLAN = chime.PLAN.with_name("lantern-rollcall-panel-plan.ko.md")
PIN = "fc0a42cb318e19eb317ae9abe36f23f97910c48c9f84ba34a4ec1eaa4dfab4b4"
OTHER = OUT.with_name("lantern-rollcall-panel-bareket.json")
OTHER_PLAN = PLAN.with_name("lantern-rollcall-panel-bareket-plan.ko.md")
OTHER_PIN = "09fcfee53973312d96e1216ca709e332580668f4cb18264a33a7b1e1c84ca140"
BASE = chime.archive.ROOT / "artifacts/chime-history"
EXTRA = range(690, 695)
FOLLOW = range(690, 697)
COHORTS = ("announced", "continuing")
RULES = {"always": "", "branch": "B", "promotion": "BP", "lagged_promotion": "BP"}


def require(ok):
    if not ok:
        raise ValueError("Invalid merchant panel evidence")


def status(key, price, day, stores, offers, units):
    """Describe observability, never infer an explicit cancellation."""
    k, sku = key
    if k[:2] not in stores:
        return "B"
    if k not in offers:
        return "P"
    if units[k].get(sku) != price:
        return "U"
    offer = offers[k]
    return "Y" if offer.start <= day < offer.end else "I"


def reconstruct(folder, base=BASE):
    files = []
    cohorts = {name: {} for name in COHORTS}
    prior = set()
    traces = {name: {} for name in COHORTS}
    for v in range(675, 697):
        path = (folder if v in EXTRA else base) / f"citymarketshops-{v}.csv"
        require(0 < path.stat().st_size <= 128_000_000)
        units = chime.Capture()
        day, offers, rec = chime.archive.read(path, units)
        stores = {k[:2] for k in offers}
        files.append(
            [
                v,
                rec["day"],
                rec["sha256"],
                rec["bytes"],
                sum(rec["days"].values()),
                len(offers),
                len(stores),
            ]
        )
        if v < FOLLOW.start:
            for k, o in offers.items():
                if day < o.start:
                    for sku, price in units[k].items():
                        cohorts["announced"].setdefault((k, sku), price)
                if v == 689 and o.start <= day and date(2026, 10, 17) < o.end:
                    for sku, price in units[k].items():
                        cohorts["continuing"][k, sku] = price
            for key, price in cohorts["announced"].items():
                if status(key, price, day, stores, offers, units) == "Y":
                    prior.add(key)
            continue
        for name, cohort in cohorts.items():
            for key, price in cohort.items():
                code = status(key, price, day, stores, offers, units)
                traces[name][key] = traces[name].get(key, "") + code
    groups = {}
    for name, cohort in cohorts.items():
        counts = Counter(
            (int(name == "announced" and key in prior), traces[name][key])
            for key in cohort
        )
        groups[name] = {
            "branches": len({k[:2] for k, _ in cohort}),
            "products": len({sku for _, sku in cohort}),
            "watches": len(cohort),
            "patterns": [[a, t, n] for (a, t), n in sorted(counts.items())],
        }
    return {"plan": chime.digest(PLAN), "files": files, "groups": groups}


def attempt(trace, positions, rule):
    """Only a Y can confirm. The mask decides which versions reach the agent."""
    reads = 0
    # In the exploratory delay check no list is available on the first read.
    previous = None
    for i in positions:
        signal = previous if rule == "lagged_promotion" else trace[i]
        previous = trace[i]
        if signal is not None and signal in RULES[rule]:
            continue
        reads += 1
        if trace[i] == "Y":
            return reads, i
        if reads == 2:
            break
    return reads, None


def score(patterns, positions):
    measures = {rule: Counter() for rule in RULES}
    for _, trace, n in patterns:
        first = trace.find("Y")
        baseline = attempt(trace, positions, "always")[1]
        for rule, row in measures.items():
            reads, hit = attempt(trace, positions, rule)
            row["reads"] += n * reads
            row["found"] += n * (hit is not None)
            row["first"] += n * (hit == first)
            row["gained"] += n * (baseline is None and hit is not None)
            row["lost"] += n * (baseline is not None and hit is None)
    return measures


def analyze(group, announced):
    patterns = group["patterns"]
    require(patterns and patterns == sorted(patterns))
    require(len({(a, t) for a, t, _ in patterns}) == len(patterns))
    require(sum(n for _, _, n in patterns) == group["watches"])
    require(0 < group["branches"] <= group["watches"])
    require(0 < group["products"] <= group["watches"])
    counts = Counter()
    by_version = [Counter() for _ in FOLLOW]
    for prior, trace, n in patterns:
        require(type(prior) is int and prior in (0, 1) and (announced or not prior))
        require(type(n) is int and n > 0)
        require(len(trace) == len(FOLLOW) and set(trace) <= set("BPUIY"))
        for row, state in zip(by_version, trace, strict=True):
            row[state] += n
        gap = trace[: len(EXTRA)]
        endpoints = trace[len(EXTRA) :]
        counts["prior"] += n * prior
        counts["sparse_any"] += n * ("Y" in endpoints)
        counts["dense_any"] += n * ("Y" in trace)
        counts["new_first"] += n * (not prior and "Y" in gap and "Y" in endpoints)
        counts["new_only"] += n * (not prior and "Y" in gap and "Y" not in endpoints)
        counts["both_endpoints"] += n * (endpoints == "YY")
        counts["hidden_gap"] += n * (endpoints == "YY" and set(gap) != {"Y"})
        for code in "BPUI":
            counts["missing_" + code] += n * (code in gap)
            counts["return_" + code] += n * (
                code in gap and trace.find(code) < trace.rfind("Y")
            )
    masks = []
    for mask in range(1 << len(EXTRA)):
        positions = [
            i for i, v in enumerate(FOLLOW) if v not in EXTRA or mask & (1 << i)
        ]
        masks.append(
            {
                "observed": [FOLLOW[i] for i in positions],
                "rules": score(patterns, positions),
            }
        )
    paired = {rule: Counter() for rule in RULES}
    for _, trace, n in patterns:
        for rule, row in paired.items():
            sparse = attempt(trace, range(len(EXTRA), len(FOLLOW)), rule)[1]
            dense = attempt(trace, range(len(FOLLOW)), rule)[1]
            row["gained"] += n * (sparse is None and dense is not None)
            row["lost"] += n * (sparse is not None and dense is None)
            row["earlier"] += n * (
                sparse is not None and dense is not None and dense < sparse
            )
    return {
        "counts": counts,
        "by_version": by_version,
        "dense_vs_sparse": paired,
        "masks": masks,
    }


def evaluate(raw):
    require(raw["plan"] == chime.digest(PLAN))
    require([r[0] for r in raw["files"]] == list(range(675, 697)))
    old = chime.verify()
    require([r for r in raw["files"] if r[0] not in EXTRA] == old["files"])
    days = [date.fromisoformat(r[1]) for r in raw["files"]]
    require(days == sorted(days) and days[15] > days[14])
    for v, _, sha, size, rows, offers, branches in raw["files"]:
        require(len(sha) == 64 and bytes.fromhex(sha))
        require(0 < size <= 128_000_000 and 0 < branches <= offers <= rows)
    require(set(raw["groups"]) == set(COHORTS))
    metrics = {k: analyze(g, k == "announced") for k, g in raw["groups"].items()}
    ref = old["metrics"]["dense"]["counts"]
    require(raw["groups"]["announced"]["watches"] == ref["enrolled"])
    available = sum(
        n
        for prior, t, n in raw["groups"]["announced"]["patterns"]
        if prior or "Y" in t[len(EXTRA) :]
    )
    require(available == ref["available"])
    return metrics


def package(raw):
    return raw | {"metrics": evaluate(raw)}


def bareket(folder):
    """Check complete offers, as this chain uses groups rather than unit prices."""
    files = json.loads(chime.archive.OUT.read_bytes())["sellers"]["bareket"]["files"]
    pages = {}
    for v in chime.archive.VERSIONS:
        p = folder / f"bareket-{v}.csv"
        require(p.stat().st_size == files[p.name]["bytes"])
        day, offers, rec = chime.archive.read(p)
        require(rec == files[p.name])
        pages[v] = day, {k[:2] for k in offers}, offers
    windows = []
    for start in range(749, 756):
        day, stores, initial = pages[start]
        last = pages[start + 7][0]
        counts = Counter()
        for k, o in initial.items():
            if not o.start <= day <= last < o.end:
                continue
            trace = ""
            for v in range(start + 1, start + 8):
                _, branches, offers = pages[v]
                if k[:2] not in branches:
                    trace += "B"
                elif k not in offers:
                    trace += "P"
                else:
                    trace += "Y" if offers[k] == o else "D"
            counts[trace] += 1
        windows.append([start, len(stores), sorted(map(list, counts.items()))])
    return {
        "plan": chime.digest(OTHER_PLAN),
        "source": chime.digest(chime.archive.OUT),
        "windows": windows,
    }


def compare(raw):
    require(raw["plan"] == chime.digest(OTHER_PLAN))
    require(raw["source"] == chime.digest(chime.archive.OUT))
    require([r[0] for r in raw["windows"]] == list(range(749, 756)))
    metrics = []
    for start, branches, pairs in raw["windows"]:
        require(branches > 0 and pairs and pairs == sorted(pairs))
        require(len(dict(pairs)) == len(pairs))
        for trace, n in pairs:
            require(len(trace) == 7 and set(trace) <= set("BPDY"))
            require(type(n) is int and n > 0)
        metrics.append(
            {
                "start": start,
                "watched": sum(n for _, n in pairs),
                "missing_branch": sum(n for t, n in pairs if "B" in t),
                "missing_promotion": sum(n for t, n in pairs if "P" in t),
                "rules": score([(0, t, n) for t, n in pairs], range(7)),
            }
        )
    return metrics


def verify(path=OUT, pin=PIN, recompute=evaluate):
    require(chime.digest(path) == pin)
    raw = json.loads(path.read_bytes())
    expected = raw.pop("metrics")
    require(expected == recompute(raw))
    require(chime.canonical(raw | {"metrics": expected}) == path.read_bytes())
    return raw | {"metrics": expected}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path)
    parser.add_argument("--base", type=Path, default=BASE)
    parser.add_argument("--bareket", type=Path)
    args = parser.parse_args()
    results = verify()
    if args.replay:
        require(package(reconstruct(args.replay, args.base)) == results)
    other = verify(OTHER, OTHER_PIN, compare)
    if args.bareket:
        raw = bareket(args.bareket)
        require(raw | {"metrics": compare(raw)} == other)
    print(
        "Verified",
        len(results["files"]),
        "City Market Shops versions and",
        len(other["windows"]),
        "Bareket windows",
    )
