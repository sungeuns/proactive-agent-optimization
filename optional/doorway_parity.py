"""Reconcile the offline scheduler with every public selection, cart and match in the study."""

import argparse
import csv
import gzip
import json
import random
import subprocess
from pathlib import Path

from tools.sale_times import require, unique

from . import doorway_burst as model
from .doorway_burst import digest, prior

MODES = ("one", "burst4", "burst8", "fresh8")
WORKER = Path(__file__).with_suffix(".cjs")


def compare(cases):
    raw = json.dumps({"cases": cases, "modes": MODES}, separators=(",", ":"))
    p = subprocess.run(
        ["node", str(WORKER)],
        input=raw,
        text=True,
        capture_output=True,
        check=False,
        timeout=100,
    )
    require(p.returncode == 0, p.stderr[-460:])
    actual = json.loads(p.stdout, object_pairs_hook=unique)
    require(len(actual) == len(cases))
    count = 0
    for trace, cell in zip(actual, cases, strict=True):
        for name, row in zip(MODES, trace, strict=True):
            audit = []
            result = model.replay(cell["paths"], cell["caps"], model.MODES[name], audit)
            require(
                row
                == [
                    result.found,
                    [list(v) for v in audit],
                    result.reads,
                    result.carts,
                    result.peak,
                ],
                name,
            )
            count += result.reads
    return count


def fixture():
    rng = random.Random(126)
    for size in (1, 2, 4, 12, 16, 17, 31, 64):
        for _ in range(6):
            paths = []
            for i in range(size):
                fees = [rng.choice([0, 40, 130]) for _ in range(4)]
                path = []
                for t in range(68):
                    rev = t // 17
                    price = rng.choice([810, 960, 1020, 1050])
                    row = [price, price, rev, price + fees[rev]]
                    path.append(row if rng.random() < 0.4 else None)
                paths.append(path)
            yield {
                "paths": paths,
                "caps": [rng.choice([760, 970, 1000]) for _ in paths],
            }


def archive(root):
    expected = model.load()
    pool = prior.stow.source.lead.pool
    for month in prior.stow.basis.MONTHS:
        path = root / (month + ".csv.gz")
        require(digest(path) == prior.stow.source.lead.board.MONTHS[month])
        with gzip.open(path, "rt", newline="") as f:
            reader = csv.reader(f)
            require(next(reader) == pool.HEADER.split(","))
            groups, slots = prior.read(reader)
        ids = {i for group, _, _ in groups for i, _ in group}
        free = {i for i in ids if pool.assignment("unsignalled-products", i)[0] < 5}
        inventory = prior.catalog(slots, ids, free)
        # Replace original identifiers by per-list array positions before comparison.
        cases = [
            {"paths": [inventory[i] for i, _ in group], "caps": [c for _, c in group]}
            for group, _, _ in groups
        ]
        count = sum(compare(cases[k : k + 300]) for k in range(0, len(cases), 300))
        rows = expected["months"][month].values()
        require(
            count == sum(row["modes"][mode]["reads"] for row in rows for mode in MODES)
        )
        print(month, len(cases) * len(MODES), count, flush=True)
        yield len(cases) * len(MODES), count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cosmetics", type=Path)
    args = parser.parse_args()
    fake = list(fixture())
    print("synthetic", len(fake) * len(MODES), compare(fake), flush=True)
    if args.cosmetics:
        print(
            "archive totals", list(map(sum, zip(*archive(args.cosmetics), strict=True)))
        )
