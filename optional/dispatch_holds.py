"""Measure whether first-hold transactions preserve both displays and records."""

import argparse
import json

from tools.sale_times import require, unique

from . import dispatch_first as earlier
from .fold import digest

lab = earlier.lab
OUT = earlier.OUT.with_name("dispatch-holds.json")
PLAN = earlier.PLAN.with_name("dispatch-holds-plan.ko.md")
PIN = "d35bb9983e28c54acc421bc35640ad517ca04e2e6bbf5356705e18ccb0d94ec6"
MODES = ("upperFirst", "upper4Batch", "upper16", "upper16Batch", "fifo16Batch")
DESIGNS = [
    (m, 2000, 512, t, True)
    for i, t in ((0, 600), (2, 800))
    for m in MODES[i:] + MODES[:i]
]


def check(data):
    total = earlier.check(data, DESIGNS, PLAN)
    require(data["prior"] == earlier.PIN)
    for store in data["stores"]:
        for c in store["cases"]:
            log = c["log"]
            require(log["single"] + sum(log["groups"]) == c["writes"])
            require(log["peak"] <= 4)
            require(log["batch"] == c["mode"].endswith("Batch"))
            require(
                sum(log["groups"])
                == (c["outcomes"].get("held", 0) if log["batch"] else 0)
            )
            require(
                all(1 <= k <= (16 if "16" in c["mode"] else 4) for k in log["groups"])
            )
    return total


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--measure", action="store_true")
    a = p.parse_args()
    if not a.measure:
        print(check(load()), "storage comparisons")
        return
    require(not OUT.exists())
    earlier.load()
    data = {
        "plan": digest(PLAN),
        "prior": earlier.PIN,
        "original": lab.PIN,
        "stores": [lab.session(s, DESIGNS, log=True) for s in [False, True]],
    }
    check(data)
    with OUT.open("x") as out:
        json.dump(data, out, separators=(",", ":"), ensure_ascii=False)
    print(digest(OUT))


if __name__ == "__main__":
    main()
