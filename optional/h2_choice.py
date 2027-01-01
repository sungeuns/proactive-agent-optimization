"""Choose a fixed public price page before seeing any future change or transfer."""

import argparse
import json
import math
import random
import subprocess
from collections import Counter
from functools import cache

from optional import h2_prices, page_cost

REPORT = h2_prices.REPORT.with_name("h2-choice.json")
WIDTHS = h2_prices.WIDTHS
GRID = (0, *(2**-i for i in range(8, -1, -1)))
SEED = 2201
TRAJECTORIES = {
    "rise": (1, 10),
    "fall": (10, 1),
    "steady3": (3, 3),
    "steady30": (30, 30),
}
SIZES = (2, 4, 8, 12, 16, 24, 32, 48, 64, 128)


def pages(watch, width):
    """Sizes of touched pages, including a possibly short final page."""
    watch = tuple(watch)
    if (
        width not in WIDTHS
        or not watch
        or len(set(watch)) != len(watch)
        or any(type(i) is not int or not 0 <= i < page_cost.ITEMS for i in watch)
    ):
        raise ValueError("Expected distinct catalogue positions in 0..216")
    starts = sorted({i - i % width for i in watch})
    return tuple(min(width, page_cost.ITEMS - start) for start in starts)


@cache
def _score(sizes, p):
    # Keep page order and ordinary additions consistent with a client-side calculator.
    cost = 0
    for size in sizes:
        cost += 96 * 24 + (96 + 12 * size) * (1 + 23 * (1 - (1 - p) ** size))
    return cost


def score(watch, width, p):
    return _score(pages(watch, width), p)


def risks(watch):
    """Maximum ratio to the cheapest of all four widths at the same grid point."""
    watch = tuple(watch)
    table = {}
    for width in WIDTHS:
        sizes = pages(watch, width)
        table[width] = [_score(sizes, p) for p in GRID]
    best = [min(column) for column in zip(*table.values(), strict=True)]
    return {
        width: max(c / floor for c, floor in zip(cost, best, strict=True))
        for width, cost in table.items()
        if all(c <= base for c, base in zip(cost, table[1], strict=True))
    }


def candidates(watch):
    return list(risks(watch))


def choose(watch):
    ratios = risks(watch)
    return min(ratios, key=lambda width: (ratios[width], width))


def cold(watch):
    watch = tuple(watch)
    return min(WIDTHS, key=lambda w: (sum(16 + s for s in pages(watch, w)), w))


def held_out():
    rng = random.Random(SEED)
    groups = {}
    for n in SIZES:
        for suffix in ("a", "b"):
            groups[f"random{n}{suffix}"] = sorted(rng.sample(range(page_cost.ITEMS), n))
    for n in (4, 8, 16, 32, 64):
        start = rng.randrange(page_cost.ITEMS - n + 1)
        groups[f"run{n}"] = list(range(start, start + n))
    return groups


def history(name):
    # Matched random draws across trajectories, disjoint from the first study's draws.
    rng = random.Random(SEED + 1)
    first, second = TRAJECTORIES[name]
    rows = None
    for tick, snapshot in enumerate(page_cost.catalog(0)):
        if rows is None:
            rows = snapshot["items"]
        else:
            rate = first if tick < 12 else second
            next_rows = []
            for key, sku, price, available in rows:
                change = rng.random() < rate / 100
                amount = 100 * rng.randrange(80, 2000)
                if amount == price:
                    amount += 100
                next_rows.append([key, sku, amount if change else price, available])
            rows = next_rows
        yield snapshot | {"items": rows}


def measure():
    payload = {
        "portfolios": held_out(),
        "histories": {name: list(history(name)) for name in TRAJECTORIES},
        "widths": WIDTHS,
    }
    process = subprocess.run(
        ["node", str(h2_prices.NODE)],
        input=json.dumps(payload).encode(),
        stdout=subprocess.PIPE,
        check=True,
        timeout=240,
    )
    return json.loads(process.stdout)


def compare(profiles, portfolios, scenarios):
    """Apply the frozen choice once per portfolio, then look up the measured cost."""
    outcomes = {}
    for name, watch in portfolios.items():
        choices = {f"fixed{w}": w for w in WIDTHS} | {
            "guarded": choose(watch),
            "cold": cold(watch),
        }
        for scenario in scenarios:
            rows = {w: profiles[f"{name}.c{scenario}.w{w}"] for w in WIDTHS}
            if len({r["prices_checked"] for r in rows.values()}) != 1:
                raise ValueError("Unequal price coverage")
            best = min(WIDTHS, key=lambda w: (rows[w]["total_bytes"], w))
            for method, width in (choices | {"hindsight": best}).items():
                outcomes.setdefault(method, []).append(
                    (
                        width,
                        rows[width],
                        rows[best]["total_bytes"],
                        rows[1]["total_bytes"],
                    )
                )
    summary = {}
    for method, runs in outcomes.items():
        ratios = sorted(row["total_bytes"] / floor for _, row, floor, _ in runs)
        summary[method] = {
            "cases": len(runs),
            "widths": dict(Counter(str(w) for w, *_ in runs)),
            "bytes": sum(row["total_bytes"] for _, row, _, _ in runs),
            "requests": sum(row["requests"] for _, row, _, _ in runs),
            "prices_checked": sum(row["prices_checked"] for _, row, _, _ in runs),
            "minimum_bytes_cases": sum(r == 1 for r in ratios),
            "above_individual": sum(
                row["total_bytes"] > individual for _, row, _, individual in runs
            ),
            "p95_to_hindsight": round(ratios[math.ceil(0.95 * len(ratios)) - 1], 6),
            "max_to_hindsight": round(ratios[-1], 6),
        }
    return summary


def summarize(profiles):
    original = json.loads(h2_prices.REPORT.read_bytes())
    h2_prices.verify(original)
    groups = held_out()
    return {
        "original": compare(
            original["profiles"], h2_prices.portfolios(), h2_prices.RATES
        ),
        "holdout": compare(profiles, groups, TRAJECTORIES),
        **{name: compare(profiles, groups, [name]) for name in TRAJECTORIES},
    }


def design():
    return {
        "seed": SEED,
        "trajectories": {k: list(v) for k, v in TRAJECTORIES.items()},
        "portfolios": held_out(),
        "decisions": {
            key: {
                "candidates": candidates(watch),
                "guarded": choose(watch),
                "cold": cold(watch),
            }
            for key, watch in (h2_prices.portfolios() | held_out()).items()
        },
        "grid": list(GRID),
        "snapshots": page_cost.SNAPSHOTS,
        "probes": 0,
        "switches": 0,
    }


def verify(report):
    if report["design"] != design() or not all(
        report[k] for k in ("node", "nghttp2", "zlib")
    ):
        raise ValueError("Unexpected experiment design")
    profiles = report["profiles"]
    seen = set()
    for scenario in TRAJECTORIES:
        snapshots = list(history(scenario))
        for name, watch in held_out().items():
            for width in WIDTHS:
                key = f"{name}.c{scenario}.w{width}"
                seen.add(key)
                row = profiles.get(key, {})
                expected = h2_prices.expected(snapshots, watch, width)
                if (
                    row.keys() != h2_prices.WIRE | expected.keys()
                    or any(
                        type(value) is not int or value < 0 for value in row.values()
                    )
                    or any(row[k] != v for k, v in expected.items())
                    or row["total_bytes"] != row["sent_bytes"] + row["received_bytes"]
                    or not 0
                    < row["setup_bytes"]
                    < row["cold_bytes"]
                    < row["total_bytes"]
                    or not 0 < row["body_bytes"] < row["received_bytes"]
                    or row["sent_bytes"] <= row["requests"] * 9
                    or row["received_bytes"] <= row["body_bytes"] + row["requests"] * 9
                ):
                    raise ValueError(f"Unexpected HTTP/2 counts for {key}")
    if profiles.keys() != seen or report["summary"] != summarize(profiles):
        raise ValueError("Unexpected totals")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--save", action="store_true", help="measure on loopback and save"
    )
    mode.add_argument(
        "--measure", action="store_true", help="measure on loopback without saving"
    )
    mode.add_argument(
        "--check", action="store_true", help="verify saved counts offline"
    )
    args = parser.parse_args()
    if args.check:
        report = json.loads(REPORT.read_bytes())
    else:
        report = measure()
        report.update(design=design(), summary=summarize(report["profiles"]))
    verify(report)
    if args.save:
        REPORT.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps(report["summary"]["holdout"], indent=2))


if __name__ == "__main__":
    main()
