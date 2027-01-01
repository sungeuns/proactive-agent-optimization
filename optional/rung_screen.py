"""Audit a single cart per installation, including both visible intervals."""

import argparse
import json

from tools.sale_times import require, unique

from . import rung_store as fixtures
from . import stamp_screen as host
from .fold import digest

PLAN = fixtures.PLAN.with_name("rung-screen-plan.ko.md")
CORE = PLAN.with_name("rung-plan.ko.md")
OUT = fixtures.OUT.with_name("rung-screen.json")
HOLD = PLAN.with_name("rung-hold.ko.md")
LEGACY = OUT
OUT = LEGACY.with_name("rung-screen-held.json")
PIN = "9e6005b676cb482a81b32f5880684b2fe90c9da9074354a121e75bd5618b7978"
PREVIOUS = "109837389d2b2804866a18c17b9654a04a80666988dbf62dde1d965aa9d4e36e"
DESIGNS = [
    ("gain", "gain", 10000),
    ("under", "gain", 9999),
    ("paid", "paid", 10000),
    ("late", "late", 10000),
    ("early", "gain", 10000),
]
METHODS = [
    "price",
    "wait",
    "move",
    "free",
    "feeSafe",
    "feePossible",
    "totalSafe",
    "totalPossible",
    "totalJSON",
    "full",
]


def check(data):
    require(data["plan"] == digest(PLAN) and data["main"] == digest(CORE))
    require(data["hold"] == digest(HOLD))
    require([x["swapped"] for x in data["stores"]] == [False, True])
    for shop in data["stores"]:
        require(shop["orders"] == 0 and len(shop["cases"]) == len(DESIGNS))
        for row in shop["cases"]:
            require(len(row["samples"]) == 3 and len(row["carts"]) == 2)
            require(set(row["methods"]) == set(METHODS))
            require(len(row["firstScreens"]) == len(row["screens"]) == len(METHODS))
            require(
                row["until"] - row["start"] == 2500
                and row["firstStart"] + 2500 < row["start"]
            )
            require(
                row["firstStart"] + max(s["last"] for s in row["firstScreens"])
                <= row["advanced"]
                <= row["samples"][1][0]
            )
            require(not set(row["carts"][0]) & set(row["carts"][1]))
            for replay in row["replay"]["devices"]:
                require(not replay["events"] and not replay["writes"])
    return len(DESIGNS) * 2 * len(METHODS)


def load():
    require(digest(OUT) == PIN and digest(LEGACY) == PREVIOUS)
    data = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--synchronized", action="store_true")
    args = parser.parse_args()
    if not args.synchronized:
        print(check(load()), "one-check watches")
        return
    require(not OUT.exists())
    data = {
        "plan": digest(PLAN),
        "main": digest(CORE),
        "hold": digest(HOLD),
        "stores": [
            host.session(i, fixtures, DESIGNS, METHODS, hold=True)
            for i in [False, True]
        ],
    }
    check(data)
    with OUT.open("x") as out:
        json.dump(data, out, separators=(",", ":"), ensure_ascii=False)
    print(digest(OUT))


if __name__ == "__main__":
    main()
