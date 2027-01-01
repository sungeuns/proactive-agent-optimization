"""Combine measured private HTTP counts and queue choices at fixed daily call budgets."""

import argparse
import json
from pathlib import Path

from pao.core import require
from tools.turns_queue import MODES

from . import turns_choice as choice
from . import turns_interest as history

RESULT = choice.RESULT.with_name("turns-http.json")


def units():
    data = json.loads(RESULT.with_name("turns-batch.json").read_bytes())
    values = []
    for event in data["normal"]:
        for group in event["arms"]:
            if not group["common"]:
                continue
            for row in group["guests"]:
                paths = [c[0] for c in row["calls"]]
                require(
                    paths
                    in (
                        ["cart", "batch"],
                        [
                            "cart",
                            "cart/update-customer",
                            "cart/add-item",
                            "cart/apply-coupon",
                        ],
                    )
                )
                require(row["again"] == row["quote"])
                values.append(len(paths))
    require(values.count(2) == values.count(4) == 24)
    return sorted(set(values))


def measure(path):
    out = {}
    for month in history.MONTHS:
        _, samples = history.archive(path / (month + ".csv.gz"), month)
        order, public = samples["main"]
        owners, groups, ids = choice.project(order, public)
        scenarios = {}
        for kind in history.KINDS:
            valid = {}
            for day, row in enumerate(public):
                for w in row:
                    if history.qualify(w, day, kind):
                        valid.setdefault(ids[w], []).append(day)
            for b in (1000, 2000):
                for n in units():
                    for mode in MODES:
                        stats = choice.play(owners, groups, valid, b // n, mode)
                        scenarios[f"{kind}-{b}-{n}-{mode}"] = stats | {
                            "http": n * stats["checks"]
                        }
        out[month] = scenarios
        print(month, "ready", flush=True)
    return out


def verify(data):
    baseline = json.loads(choice.RESULT.read_bytes())
    require(set(data) == set(history.MONTHS))
    for month, rows in data.items():
        require(len(rows) == 48)
        for kind in history.KINDS:
            for b in (1000, 2000):
                for n in units():
                    for mode in MODES:
                        stats = rows[f"{kind}-{b}-{n}-{mode}"]
                        require(stats["http"] == n * stats["checks"] <= b * 14)
                        require(
                            0
                            <= stats["first"]
                            <= stats["continuous"]
                            <= stats["eligible"] - stats["absent"]
                            <= stats["checks"]
                        )
                        require(
                            0
                            <= stats["never_served"]
                            <= min(stats["absent"], stats["people"])
                        )
                        if b // n == 500:
                            expected = baseline[month]["main"][kind]["500"][mode]
                            require(
                                stats == expected | {"http": n * expected["checks"]}
                            )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--archives", type=Path)
    p.add_argument("--measure", action="store_true")
    a = p.parse_args()
    require(not a.measure or a.archives)
    d = measure(a.archives) if a.archives else json.loads(RESULT.read_bytes())
    verify(d)
    raw = choice.canonical(d)
    if a.measure:
        with RESULT.open("xb") as f:
            f.write(raw)
    require(raw == RESULT.read_bytes())
    print("Verified 192 comparisons at fixed request budgets.")
