"""Apply the same queue ordering rules to two new store calendars."""

import argparse
import json
from functools import partial
from itertools import permutations
from pathlib import Path

from . import catch_renew_bank_shop_queue as q
from .catch_renew_bank_shop_rotation_cases import inputs

pool, lab, need = q.pool, q.lab, q.need
PLAN = lab.ROOT / f"research/{lab.BASE}-rotation-plan.ko.md"
OUT = lab.OUT.with_name(lab.BASE + "-rotation.json")
PIN = "8a94752ebaba14c994e0b4546e5b7822a2635218f579062f1ae6f5509877519c"


def refs():
    return lab.refs() | {
        p.name: lab.digest(p)
        for p in (
            PLAN,
            q.PLAN,
            pool.PLAN,
            *(
                Path(__file__).with_name("catch_renew_bank_shop_rotation" + ext)
                for ext in ("_cases.py", "_live.py", "_run.sh")
            ),
        )
    }


def collect(path):
    return {"stores": lab.import_runs(path)["stores"], "files": refs()}


def audit(doc):
    need(len(doc["stores"]) == 2 and doc["files"] == refs())
    reports = []
    for zone, shop in enumerate(doc["stores"]):
        lab.validate(shop, zone, partial(inputs, zone=zone))
        days = list(lab.panel(shop, "settled"))
        active = list(q.public_days([[(v, h) for v, h, _ in row] for row in days]))
        truth = pool.windows(days)
        need(len(truth) == 42)
        need(
            {(i, s, t) for t, r in enumerate(active) for i, s, _ in r}
            == {(i, s, t) for (i, s), ts in truth.items() for t in ts}
        )
        upper = pool.maximum(truth.values(), 4, 8, 8, 2, True)
        report = {"upper": upper}
        for style in q.STYLES:
            outcomes = [q.run(active, style, rank) for rank in permutations(range(7))]
            need(len(outcomes) == 5040 and all(n <= upper for n, _, _ in outcomes))
            summary = {}
            for metric, arr in {
                "hits": [n for n, _, _ in outcomes],
                "first": [n - late for n, _, late in outcomes],
                "coverage": [c for _, c, _ in outcomes],
            }.items():
                summary[metric] = [min(arr), max(arr), sum(arr)]
            summary["best"] = sum(n == upper for n, _, _ in outcomes)
            report[style] = summary
        reports.append(report)
    return reports


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--inputs", type=Path)
    raw = args.parse_args().inputs
    if raw:
        doc = collect(raw)
    else:
        need(lab.digest(OUT) == PIN)
        doc = json.loads(OUT.read_bytes())
    for result in audit(doc):
        print(result)
