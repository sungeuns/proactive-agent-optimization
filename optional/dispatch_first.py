"""An exploratory comparison of work order under tighter personal deadlines."""

import argparse
import json

from tools.sale_times import require, unique

from . import dispatch_screen as lab
from .fold import digest

OUT = lab.OUT.with_name("dispatch-first.json")
PLAN = lab.PLAN.with_name("dispatch-first-plan.ko.md")
PIN = "e546d0a7d2bb9cf736a6950ecffa2460b0044973ab3dedad24b26e1ce5858470"
MODES = ("shared", "unitFirst", "upperFirst")
TIMES = (600, 800, 1000)
DESIGNS = [
    (m, 2000, 512, t, dense)
    for dense in [False, True]
    for j, t in enumerate(TIMES)
    for m in MODES[j:] + MODES[:j]
]


def check(data, designs=DESIGNS, plan=PLAN):
    require(data["plan"] == digest(plan) and data["original"] == lab.PIN)
    require([s["swap"] for s in data["stores"]] == [False, True])
    for shop in data["stores"]:
        require(shop["orders"] == 0)
        cases = shop["cases"]
        require(
            [(c["mode"], c["width"], c["n"], c["duration"], c["dense"]) for c in cases]
            == (designs[::-1] if shop["swap"] else designs)
        )
        for c in cases:
            require(c["until"] - c["start"] == c["duration"])
            require(c["sample"][2] == shop["before"][-1][2])
            require(sum(c["outcomes"].values()) == sum(c["replay"].values()) == c["n"])
            require(set(c["replay"]) <= {"duplicate", "closed", "late"})
            require(len(c["carts"]) <= c["checks"] <= 4)
    return sum(len(shop["cases"]) for shop in data["stores"])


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
        print(check(load()), "scheduling comparisons")
        return
    require(not OUT.exists())
    lab.load()
    data = {
        "plan": digest(PLAN),
        "original": lab.PIN,
        "stores": [lab.session(s, DESIGNS) for s in [False, True]],
    }
    check(data)
    with OUT.open("x") as out:
        json.dump(data, out, separators=(",", ":"), ensure_ascii=False)
    print(digest(OUT))


if __name__ == "__main__":
    main()
