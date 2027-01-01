"""Quarter-second synthetic edit replay. No merchant connections or user data."""

import argparse
import hashlib
import json
from pathlib import Path
from random import Random

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "results/lantern-knock-wait.json"
PLAN = ROOT / "research/lantern-knock-wait-plan.ko.md"
POLICIES = {
    "immediate": (0, 18),
    "wait": (6, 18),
    "ignore": (None, 18),
    "original": (0, 42),
    "wait_only": (6, 42),
    "no_probe": (None, 42),
}


def samples(seed, edits):
    rng = Random(seed)
    rows = []
    for _ in range(512):
        final = rng.choice([x for x in range(6, 43) if x != 40])
        if edits == 1:
            t = rng.choice(range(2 - seed % 2, min(40, final), 2))
            rows.append(((t, final),))
        else:
            interim = rng.choice([x for x in range(6, 43) if x not in (40, final)])
            first = rng.choice(range(2 - seed % 2, min(40, interim - 1, final - 1), 2))
            second = rng.randrange(first + 1, min(interim, final))
            rows.append(((first, interim), (second, final)))
    return rows


def trace(row, lag, delay, probe, unit=97500):
    start = row[-1][1]
    end = start + 12
    # A start wake enters the queue when delivered. It contains no price or date.
    wake = 56 if lag is None else start + lag
    due = min(42, probe, wake)
    if delay is not None:
        due = min(due, row[0][0] + delay)
    queries = []
    for _ in range(2):
        if due >= 56:
            break
        queries.append(due)
        if start <= due < end:
            if unit > 98000:
                break
            return queries, 1, unit + 2500 <= 100000 and due + 5 < end
        hint = 40
        for changed, latest in row:
            if changed <= due:
                hint = latest
        next_due = hint + 2 if hint > due else 42
        due = min(wake if wake > due else 56, next_due if next_due > due else 56)
    return queries, 0, False


def evaluate(rows, lag, delay, probe):
    hits = set()
    reads = carts = 0
    for i, row in enumerate(rows):
        checks, cart, shown = trace(row, lag, delay, probe)
        reads += len(checks)
        carts += cart
        if shown:
            hits.add(i)
    return hits, {"shown": len(hits), "extra_reads": reads, "carts": carts}


def compare(rows, lag, fit=None):
    scores = [evaluate(rows, lag, None, t)[1]["shown"] for t in range(1, 43)]
    best = scores.index(max(scores)) + 1
    arms = {
        **POLICIES,
        "best": (None, best),
        "trained": (None, fit if fit is not None else best),
    }
    runs = {name: evaluate(rows, lag, *policy) for name, policy in arms.items()}
    hits = runs["wait"][0]
    examples = {}
    for name, (other, result) in runs.items():
        result.update(wait_gain=len(hits - other), wait_loss=len(other - hits))
        for k, subset in (("gain", hits - other), ("loss", other - hits)):
            if name == "ignore" and subset:
                row = rows[min(subset)]
                examples[k] = {
                    "edits": [list(pair) for pair in row],
                    "queries": {
                        p: trace(row, lag, *arms[p])[0] for p in ("ignore", "wait")
                    },
                }
    return {
        "best_tick": best,
        "fit_tick": arms["trained"][1],
        "grid": scores,
        "arms": {n: v[1] for n, v in runs.items()},
        "examples": examples,
    }


def report():
    cases = {}
    for edits in (1, 2):
        first = samples(160, edits)
        second = samples(161, edits)
        for lag in (1, 6, 9, None):
            fit = compare(first, lag)
            test = compare(second, lag, fit["best_tick"])
            cases[f"edits_{edits}_lag_{lag}"] = {"fit": fit, "test": test}
    return {
        "tick_ms": 250,
        "rows_per_group": 512,
        "scope": "synthetic",
        "plan": hashlib.sha256(PLAN.read_bytes()).hexdigest(),
        "cases": cases,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    data = json.dumps(report(), sort_keys=True, indent=2) + "\n"
    if args.write:
        FILE.write_text(data, encoding="utf-8")
    elif FILE.read_text(encoding="utf-8") != data:
        raise SystemExit("Wait simulation changed")
    print("Knock wait simulation verified")


if __name__ == "__main__":
    main()
