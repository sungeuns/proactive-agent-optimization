"""Capture the matching-price / divergent-freight controls in two local shops."""

import argparse
import json
import shutil
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from itertools import pairwise
from pathlib import Path
from statistics import median
from unittest.mock import patch

from tools.sale_times import require, unique

from . import patrol_store as lab
from .fold import clock, digest

PLAN = lab.PLAN.with_name("stamp-store-plan.ko.md")
OUT = lab.OUT.with_name("stamp-store.json")
PIN = "8b15b867473f65498ce8a50bc60e7b3c6ba78438676362f0eaef0ae9f81425cf"
ROLES = ("gain", "loss", "flash", "quiet", "restock", "price", "paid", "free")
PERMUTATION = (6, 7, 3, 2, 5, 4, 0, 1)
# Code order follows ROLES, not the store's product numbers. Each frame fully
# determines its prices, fee class, inventory and the two shipping policies.
STEPS = (
    ("initial", "AAAAAAAA"),
    ("missed", "AAAAAAAA"),
    ("nextPrice", "BBAABLBB"),
    ("outside", "BBAABLBB"),
    ("other", "BBAABLCB"),
    ("quietChange", "BBAABLCB"),
    ("restored", "BBAABLCB"),
    ("charge", "BBAABLCB"),
    ("waive", "BBAABLCB"),
    ("raise", "CBABCLCC"),
    ("minimum", "CBABCLCC"),
    ("secondRaise", "CCABCLDC"),
    ("minimumEnd", "CCABCLDC"),
    ("afterEnd", "CDABCLCC"),
    ("repeat", "CDABCLCC"),
)
MISSED = {
    "all": (),
    "firstGap": (1,),
    "lateStart": (0, 1),
    "quietGap": (5,),
    "rateGap": (8,),
    "thresholdGap": (10, 12),
    "mixed": (1, 5, 8, 10, 12),
    "even": tuple(range(1, 15, 2)),
    "endpoints": tuple(range(1, 14)),
}


def masks():
    return {
        name: [i for i in range(len(STEPS)) if i not in missing]
        for name, missing in MISSED.items()
    }


def roles(swapped):
    return dict(
        zip(
            ROLES,
            (lab.SKUS[i] for i in (PERMUTATION if swapped else range(8))),
            strict=True,
        )
    )


def config(i, mapping):
    members = (
        ("loss", "free")
        if i == 0
        else ("gain", "flash", "free")
        if i == 1
        else ("gain", "restock", "free")
        if i < 5
        else ("gain", "quiet", "restock", "free")
    )
    absent = {1: "restock", 5: "price"}.get(i)
    codes = dict(zip(ROLES, STEPS[i][1], strict=True))
    by_id = {value: key for key, value in mapping.items()}
    return {
        "codes": "".join(codes[by_id[s]] for s in lab.SKUS),
        "members": "".join("1" if by_id[s] in members else "0" for s in lab.SKUS),
        "missing": -1 if absent is None else lab.SKUS.index(mapping[absent]),
        "special": 301 if i == 7 else 0,
        "minimum": 9701 if i in (10, 11) else 20000,
        "outside": i == 3,
    }


@contextmanager
def store():
    # Reuse the approved eight products and the existing fresh-cart reader.
    shop = lab.shop
    runtime = shop.sparse.zone_store.fold_store.tray.bounds_store.lab
    _, marker, body = shop._hook().partition("],true))")
    src = "require " + json.dumps(str(Path(shop.__file__).with_suffix(".php"))) + ";"
    require(marker and body.count(src) == 1)
    target = "require " + json.dumps(str(Path(__file__).with_suffix(".php"))) + ";"
    hook = "if (in_array($role,['stamp_edit'" + marker + body.replace(src, target)
    with patch.object(runtime, "HOOK", hook + runtime.HOOK), lab.store() as state:
        yield state


def session(swapped):
    node = shutil.which("node")
    require(node and Path(node).is_absolute())
    mapping = roles(swapped)
    with store() as (ask, ids, runtime), ThreadPoolExecutor(2) as pool:
        record = {
            "roles": mapping,
            "versions": ask("versions"),
            "node": subprocess.check_output(
                [node, "--version"], env=runtime["env"], text=True
            ).strip(),
            "steps": [key for key, _ in STEPS],
            "samples": [],
            "carts": [],
            "timing": [],
            "rejected": [],
        }
        for i, (label, _) in enumerate(STEPS):
            info = {"start": clock()}
            require(ask("stamp_edit", **config(i, mapping)) == {"applied": True})
            info["applied"] = clock()
            reading = lab.sample(node, ids, runtime)
            info["sampled"] = clock()
            record["samples"].append(reading)
            carts = {}
            jobs = {pc: pool.submit(lab.observed, ask, pc) for pc in lab.CODES}
            for pc, job in jobs.items():
                a, b, result = job.result()
                info[pc] = [a, b]
                carts[pc] = result["rows"]
                require(carts[pc] == lab.projection(reading[2], pc))
                record["rejected"].extend(
                    [[i, pc, *error] for error in result["rejected"]]
                )
            record["carts"].append(carts)
            record["timing"].append(info)
            print(swapped, i, label, reading[1] - reading[0], flush=True)
        record["orders"] = ask("orders")["count"]
        return record


def describe(rows, visible):
    first = next((i for i, r in enumerate(rows) if lab.eligible(r)), None)
    observed = next((i for i in visible if lab.eligible(rows[i])), None)
    if first is None:
        return "never"
    if observed is None:
        return "missed"
    return "same" if first == observed else "later"


def replay(carts, visible):
    """Only replay hypothetical availability. No synthetic claims about delivery."""
    result = Counter()
    for pc in lab.CODES:
        for j in range(len(lab.SKUS)):
            rows = [frame[pc][j] for frame in carts]
            result[describe(rows, visible)] += 1
            for old, new in pairwise(visible):
                if new == old + 1:
                    continue
                prior, current = rows[old], rows[new]
                if prior[3] is None or current[1] is None:
                    result["unavailable"] += 1
                    continue
                stale = int(prior[3]) + int(current[1]) <= lab.LIMIT
                actual = lab.eligible(current)
                if stale != actual:
                    result["falsePositive" if stale else "falseNegative"] += 1
                else:
                    result["agree"] += 1
    return dict(result)


def check(data):
    require(
        data["plan"] == digest(PLAN)
        and data["budget"] == lab.LIMIT
        and data["masks"] == masks()
    )
    require(len(data["stores"]) == 2)
    times = []
    prev = 0
    controls = []
    for k, shop in enumerate(data["stores"]):
        require(
            shop["orders"] == 0
            and shop["roles"] == roles(bool(k))
            and shop["steps"] == [name for name, _ in STEPS]
        )
        require(
            shop["versions"]["wordpress"] == "7.2"
            and shop["versions"]["woocommerce"] == "11.4.1"
        )
        rejected = []
        normalized = []
        for i, (_, sample, carts, timing) in enumerate(
            zip(
                shop["steps"],
                shop["samples"],
                shop["carts"],
                shop["timing"],
                strict=True,
            )
        ):
            a, b, raw = sample
            require(
                prev
                <= timing["start"]
                < timing["applied"]
                <= a
                < b
                <= timing["sampled"]
            )
            times.append(b - a)
            require(
                [r[0] for r in raw["items"]] == list(lab.SKUS)
                and set(carts) == set(lab.CODES)
            )
            for pc in lab.CODES:
                t, u = timing[pc]
                require(
                    timing["sampled"] <= t < u and carts[pc] == lab.projection(raw, pc)
                )
                prev = max(prev, u)
                rejected.extend(
                    [i, pc, s, 400, "woocommerce_rest_product_out_of_stock"]
                    for s, p, _, _ in carts[pc]
                    if p is None
                )
            normalized.append(
                [
                    [
                        carts[pc][lab.SKUS.index(shop["roles"][role])][1:]
                        for role in ROLES
                    ]
                    for pc in lab.CODES
                ]
            )
        require(len(rejected) == 4 and rejected == shop["rejected"])
        require(normalized[2] == normalized[3] and normalized[13] == normalized[14])
        controls.append(normalized)
    require(controls[0] == controls[1])
    return {
        "samples": len(times),
        "carts": len(times) * len(lab.SKUS) * len(lab.CODES),
        "ms": [min(times), median(times), max(times)],
        "perShop": {
            k: replay(data["stores"][0]["carts"], v) for k, v in masks().items()
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", action="store_true")
    args = parser.parse_args()
    if args.capture:
        require(not OUT.exists())
        data = {
            "plan": digest(PLAN),
            "budget": lab.LIMIT,
            "masks": masks(),
            "stores": [session(False), session(True)],
        }
        check(data)
        with OUT.open("x") as f:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
            f.write("\n")
    require(args.capture or digest(OUT) == PIN)
    print(digest(OUT), check(json.loads(OUT.read_bytes(), object_pairs_hook=unique)))


if __name__ == "__main__":
    main()
