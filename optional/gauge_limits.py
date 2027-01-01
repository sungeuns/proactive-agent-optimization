"""One-shot decisions from recorded Store API totals. No live store or browser."""

import hashlib
import json
from collections import Counter, defaultdict

from tools.sale_times import require, unique

from . import gauge_screen as source

ROOT = source.OUT.parents[2]
OUT = ROOT / "results/gauge-limits.json"
PLAN = ROOT / "research/gauge-limits-plan.ko.md"
PIN = "d2e1517286ddb5e0fce4ee155ffdebfa0c33e8a2ae7ea8f5dd32eb7d24a684f5"
STEPS = (1, 2, 5, 10, 25, 50, 100, 500)
MODES = tuple((kind, n) for kind in ("total", "fees") for n in STEPS) + (("bit", 1),)
GRID = range(9940, 10041)
N = 12
NEVER = N + 1


def band(unit, total, kind, step):
    """Return public tag and inclusive feasible interval using nonnegative fees."""
    if kind == "bit":
        return (1, unit, 10000) if total <= 10000 else (0, max(unit, 10001), None)
    shift = unit if kind == "fees" else 0
    tag = (total - shift + step - 1) // step * step
    top = tag + shift
    return tag, max(unit, top - step + 1), top


def choose(intervals, budget, cautious):
    for d, (_, lower, upper) in enumerate(intervals, 1):
        value = upper if cautious else lower
        if value is not None and value <= budget:
            return d
    return NEVER


def first_at(totals, budget):
    return next((d for d, t in enumerate(totals, 1) if t <= budget), NEVER)


def outcome(totals, budget, stop, check, first):
    """Stop is exclusive. An over-budget check still consumes permission."""
    used = check < stop
    success = used and totals[check - 1] <= budget
    return (
        int(used),
        int(success and check == first),
        int(success and check != first),
        int(used and not success),
    )


def prepare(shop, seller, disclosures):
    cases = shop["cases"]
    require(len(cases) == N)
    sample = next(
        (
            d
            for d, c in enumerate(cases, 1)
            if any(row[2] < 10001 + int(k[1:]) for k, row in c["samples"].items())
        ),
        NEVER,
    )
    matrix = []
    for i, sku in enumerate(source.lab.SKUS):
        unit = 9700 + i
        totals = [c["truth"][sku][2] for c in cases]
        # Keep the public observation separate from the independent guest answer.
        public = [
            seller["cases"][c["scene"]]["api"]["rows"][source.CODE][sku][2]
            for c in cases
        ]
        require(public == totals)
        fields = {}
        for kind, step in MODES:
            name = "bit" if kind == "bit" else f"{kind}_{step}"
            intervals = [band(unit, t, kind, step) for t in public]
            fields[name] = intervals
            compatible = defaultdict(set)
            for total, (tag, lo, hi) in zip(totals, intervals, strict=True):
                require(lo <= total and (hi is None or total <= hi))
                compatible[tag].add(total)
            disclosures[name]["single"] += sum(
                len(compatible[tag]) == 1 for tag, _, _ in intervals
            )
            disclosures[name]["groups"] += len(compatible)
        for d, c in enumerate(cases, 1):
            require(fields["total_500"][d - 1][0] == c["caps"]["api"][i])
            require(
                (choose(fields["total_500"], 10000, True) == d)
                == (sku in c["requests"]["want"]["json"])
            )
            require((i % N + 1 == d) == (sku in c["requests"]["want"]["slots"]))
            require((sample == d) == (sku in c["requests"]["want"]["sample"]))
        matrix.append((sku, unit, totals, fields))
    for name in matrix[0][3]:
        for d in range(N):
            payload = [[sku, fields[name][d][0]] for sku, _, _, fields in matrix]
            size = len(json.dumps(payload, separators=(",", ":")).encode())
            if name == "total_500":
                require(size == cases[d]["requests"]["bytes"][-1])
            disclosures[name]["bytes"] += size
    return matrix, sample


def population(matrix, budgets, revoke):
    weights = [(NEVER, 3), (5, 1)] if revoke else [(NEVER, 1)]
    entries = []
    summary = Counter(
        registered=0, already=0, revoked=0, cancelled_before_first=0, eligible=0
    )
    for i, (_, unit, totals, _) in enumerate(matrix):
        for b in budgets:
            for stop, weight in weights:
                if unit + 301 <= b:
                    summary["already"] += weight
                    continue
                summary["registered"] += weight
                summary["revoked"] += weight * (stop < NEVER)
                first = first_at(totals, b)
                summary["eligible"] += weight * (first < stop)
                summary["cancelled_before_first"] += weight * (stop <= first < NEVER)
                entries.append((i, b, stop, weight, first))
    return entries, summary


def best_round(matrix, entries, any_hit):
    scores = [0] * N
    for i, b, stop, w, first in entries:
        for d, t in enumerate(matrix[i][2], 1):
            if d < stop and (t <= b if any_hit else d == first):
                scores[d - 1] += w
    return scores.index(max(scores)) + 1


def run_pair(shops, budgets, revoke):
    groups = [population(matrix, budgets, revoke) for matrix, _ in shops]
    selected = [
        {
            label: best_round(shops[s][0], entries, flag)
            for label, flag in (("first", False), ("any", True))
        }
        for s, (entries, _) in enumerate(groups)
    ]
    all_counts = Counter()
    rows = defaultdict(lambda: [0, 0, 0, 0])
    for shop, ((matrix, sample), (entries, summary)) in enumerate(
        zip(shops, groups, strict=True)
    ):
        all_counts.update(summary)
        days = {"sample": sample}
        for offset, name in ((0, "oracle"), (1, "transfer")):
            for label, d in selected[shop ^ offset].items():
                days[f"{name}_{label}"] = d
        for i, b, stop, w, first in entries:
            _, _, totals, fields = matrix[i]
            actions = {
                **days,
                "rotation": i % N + 1,
                "transfer_item": first_at(shops[1 - shop][0][i][2], b),
            }
            for name, intervals in fields.items():
                actions[name] = choose(intervals, b, True)
                actions["possible_" + name] = choose(intervals, b, False)
            for name, d in actions.items():
                row = rows[name]
                for j, flag in enumerate(outcome(totals, b, stop, d, first)):
                    row[j] += w * flag
    result = {}
    for name, (calls, first, later, over) in rows.items():
        merchant = (
            48
            if name == "sample"
            else (
                0
                if name == "rotation" or name.startswith(("oracle_", "transfer_"))
                else 1152
            )
        )
        result[name] = {
            "checks": calls,
            "first": first,
            "later": later,
            "any": first + later,
            "over": over,
            "merchant": merchant,
        }
        require(calls == first + later + over and calls <= all_counts["registered"])
        require(first + later <= all_counts["eligible"])
        if name in shops[0][0][0][3]:
            require(over == 0)
    require(result["total_1"]["first"] == all_counts["eligible"])
    require(result["total_1"] == result["fees_1"] == result["possible_total_1"])
    return {"population": dict(all_counts), "best": selected, "methods": result}


def replay():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PIN)
    disclosures = defaultdict(Counter)
    shops = [
        prepare(shop, seller, disclosures)
        for shop, seller in zip(
            source.load()["shops"], source.lab.load()["shops"], strict=True
        )
    ]
    cohorts = {str(b): run_pair(shops, [b], False) for b in (9999, 10000, 10001)}
    cohorts["grid"] = run_pair(shops, GRID, False)
    cohorts["withdraw"] = run_pair(shops, GRID, True)
    return {
        "plan_sha256": PIN,
        "screen_sha256": source.PIN,
        "seller_sha256": source.lab.PIN,
        "disclosure": dict(disclosures),
        "cohorts": cohorts,
    }


def main():
    require(replay() == json.loads(OUT.read_text(), object_pairs_hook=unique))
    print("Verified one-check budget sensitivity.")


if __name__ == "__main__":
    main()
