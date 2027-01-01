"""A paid one-won threshold crossing and rounded delivered prices in two local shops."""

import argparse
import json
import shutil
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from statistics import median
from unittest.mock import patch

from tools.sale_times import require, unique

from . import patrol_store as lab
from .fold import clock, digest

PLAN = lab.PLAN.with_name("rung-store-plan.ko.md")
OUT = lab.OUT.with_name("rung-store.json")
PIN = "1a9c6b32fd0091cfdbb6f54c08a9e8e3d946fd86e750f0969c07e208498c4f23"
BUDGETS = [9499, 9500, 9501, 9600, 9750, 9900, 9999, 10000, 10001, 10030]
QUANTA = [100, 500, 1000]
ROLES = ("gain", "price", "late", "flash", "restock", "deep", "paid", "never")
STEPS = (
    # Each row contains a name, 63122 class cost and 04524 flat cost.
    ("initial", 301, 301),
    ("oneWon", 300, 301),
    ("below", 299, 301),
    ("short", 275, 300),
    ("shortEnd", 276, 299),
    ("firstCut", 250, 275),
    ("secondCut", 249, 276),
    ("thirdCut", 200, 301),
    ("free", 0, 301),
    ("paid", 301, 301),
    ("lower", 0, 301),
    ("middle", 0, 301),
    ("upper", 0, 301),
    ("charge", 301, 301),
    ("restore", 301, 301),
    ("repeat", 301, 301),
)


def roles(swapped):
    order = (6, 7, 3, 2, 5, 4, 0, 1) if swapped else range(8)
    return dict(zip(ROLES, (lab.SKUS[j] for j in order), strict=True))


def config(i, mapping):
    require(
        type(i) is int
        and 0 <= i < len(STEPS)
        and mapping in (roles(True), roles(False))
    )
    _, special, base = STEPS[i]
    prices = {
        "gain": 9700,
        "price": {2: 9699, 3: 9698}.get(i, 9700),
        "late": 9701,
        "flash": 9725,
        "restock": 9700,
        "deep": {5: 9449, 6: 9199, 7: 8699}.get(i, 9750),
        "paid": 9700,
        "never": 9999,
    }
    if 10 <= i <= 13:
        prices["gain"], prices["late"], prices["restock"] = (
            (9499, 8999, 9500),
            (9500, 9000, 9499),
            (9501, 9001, 9501),
            (9501, 9001, 9501),
        )[i - 10]
    members = {"gain", "late", "restock"}
    if i < 5 or i >= 14:
        members.add("flash")
    keys = {sku: key for key, sku in mapping.items()}
    return {
        "special": special,
        "base": base,
        "prices": [prices[keys[sku]] for sku in lab.SKUS],
        "members": [keys[sku] in members for sku in lab.SKUS],
        "missing": lab.SKUS.index(mapping["restock"]) if i in (1, 8) else -1,
    }


@contextmanager
def store():
    shop = lab.shop
    runtime = shop.sparse.zone_store.fold_store.tray.bounds_store.lab
    _, marker, body = shop._hook().partition("],true))")
    src = "require " + json.dumps(str(Path(shop.__file__).with_suffix(".php"))) + ";"
    require(marker and body.count(src) == 1)
    target = "require " + json.dumps(str(Path(__file__).with_suffix(".php"))) + ";"
    hook = "if (in_array($role,['rung_edit'" + marker + body.replace(src, target)
    with patch.object(runtime, "HOOK", hook + runtime.HOOK), lab.store() as state:
        yield state


def session(swapped):
    node = shutil.which("node")
    require(node and Path(node).is_absolute())
    mapping = roles(swapped)
    with store() as (ask, ids, runtime), ThreadPoolExecutor(2) as pool:
        shop = {
            "roles": mapping,
            "versions": ask("versions"),
            "node": subprocess.check_output(
                [node, "--version"], env=runtime["env"], text=True
            ).strip(),
            "steps": [s[0] for s in STEPS],
            "samples": [],
            "carts": [],
            "timing": [],
            "rejected": [],
        }
        for i, (name, *_) in enumerate(STEPS):
            timing = {"start": clock()}
            require(ask("rung_edit", **config(i, mapping)) == {"applied": True})
            timing["applied"] = clock()
            sample = lab.sample(node, ids, runtime)
            timing["sampled"] = clock()
            shop["samples"].append(sample)
            jobs = {pc: pool.submit(lab.observed, ask, pc) for pc in lab.CODES}
            carts = {}
            for pc, job in jobs.items():
                a, b, response = job.result()
                timing[pc] = [a, b]
                carts[pc] = response["rows"]
                require(carts[pc] == lab.projection(sample[2], pc))
                shop["rejected"].extend([i, pc, *r] for r in response["rejected"])
            shop["carts"].append(carts)
            shop["timing"].append(timing)
            print(swapped, i + 1, name, sample[1] - sample[0], flush=True)
        shop["orders"] = ask("orders")["count"]
        return shop


def upper(amount, step):
    return ((amount + step - 1) // step) * step


def compare(tracks, budget, step):
    counts = Counter()
    for totals in tracks:
        exact = next(
            (i for i, t in enumerate(totals) if t is not None and t <= budget), None
        )
        first = next(
            (
                i
                for i, t in enumerate(totals)
                if t is not None and upper(t, step) <= budget
            ),
            None,
        )
        require(first is None or (totals[first] <= budget and exact <= first))
        if exact is None:
            counts["never"] += 1
        elif first is None:
            counts["missed"] += 1
        else:
            counts["same" if first == exact else "later"] += 1
    return [counts[key] for key in ("same", "later", "missed", "never")]


def check(data):
    require(data["plan"] == digest(PLAN) and data["budget"] == lab.LIMIT)
    require(
        data["quanta"] == QUANTA
        and data["budgets"] == BUDGETS
        and len(data["stores"]) == 2
    )
    elapsed = []
    previous = 0
    controls = []
    for swapped, shop in enumerate(data["stores"]):
        mapping = roles(bool(swapped))
        require(
            shop["roles"] == mapping
            and shop["orders"] == 0
            and shop["steps"] == [s[0] for s in STEPS]
        )
        require(
            shop["versions"]["wordpress"] == "7.2"
            and shop["versions"]["woocommerce"] == "11.4.1"
        )
        rejected = []
        frames = []
        for i, (_, sample, timing, carts) in enumerate(
            zip(STEPS, shop["samples"], shop["timing"], shop["carts"], strict=True)
        ):
            a, b, raw = sample
            require(
                previous
                <= timing["start"]
                < timing["applied"]
                <= a
                < b
                <= timing["sampled"]
            )
            elapsed.append(b - a)
            edit = config(i, mapping)
            require(
                raw["zones"]
                == {
                    "default": [edit["base"], edit["base"], 20000],
                    "63122": [301, edit["special"], 20000],
                }
            )
            require(
                raw["items"]
                == [
                    [
                        sku,
                        *(
                            [None, None]
                            if j == edit["missing"]
                            else [str(edit["prices"][j]), "11000"]
                        ),
                        edit["members"][j],
                    ]
                    for j, sku in enumerate(lab.SKUS)
                ]
            )
            require(set(carts) == set(lab.CODES))
            for pc in lab.CODES:
                x, y = timing[pc]
                require(
                    timing["sampled"] <= x < y and carts[pc] == lab.projection(raw, pc)
                )
                previous = max(previous, y)
                if edit["missing"] != -1:
                    rejected.append(
                        [
                            i,
                            pc,
                            mapping["restock"],
                            400,
                            "woocommerce_rest_product_out_of_stock",
                        ]
                    )
            frames.append(
                [
                    carts[pc][lab.SKUS.index(mapping[role])][1:]
                    for pc in lab.CODES
                    for role in ROLES
                ]
            )
        require(
            shop["rejected"] == rejected
            and len(rejected) == 4
            and frames[0] == frames[-2] == frames[-1]
        )
        require(all(int(p) <= lab.LIMIT < int(t) for p, t, _ in frames[0]))
        controls.append(frames)
    require(controls[0] == controls[1])
    tracks = [
        [int(t) if t else None for _, t, _ in record]
        for record in zip(*controls[0], strict=True)
    ]
    return {
        "samples": len(elapsed),
        "ms": [min(elapsed), median(elapsed), max(elapsed)],
        "carts": len(tracks) * len(elapsed),
        "perShop": {b: [compare(tracks, b, q) for q in QUANTA] for b in BUDGETS},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    if args.measure:
        require(not OUT.exists())
        data = {
            "plan": digest(PLAN),
            "budget": lab.LIMIT,
            "budgets": BUDGETS,
            "quanta": QUANTA,
            "stores": [session(False), session(True)],
        }
        check(data)
        with OUT.open("x") as f:
            json.dump(data, f, separators=(",", ":"))
            f.write("\n")
    require(args.measure or digest(OUT) == PIN)
    print(digest(OUT), check(json.loads(OUT.read_bytes(), object_pairs_hook=unique)))


if __name__ == "__main__":
    main()
