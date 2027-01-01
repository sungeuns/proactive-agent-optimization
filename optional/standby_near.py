"""Compare a local agent with an authorized nearby guest checkout host."""

import argparse
import json

from tools.sale_times import require, unique

from . import standby as lab
from .fold import digest

OUT = lab.OUT.with_name("standby-near.json")
PLAN = lab.PLAN.with_name("standby-near-plan.ko.md")
PIN = "b7910cafeaaa8b949775d28aae1f344675dda1d06c5789e943b6b25a14440683"
TRIALS = [
    (800, "same", "json", True, delay, near, False)
    for delays in ((20, 50, 100, 150), (100, 150, 20, 50))
    for delay in delays
    for near in ((False, True) if delays[0] == 20 else (True, False))
] + [(800, "same", "json", True, 50, True, True)]


def check(data):
    total = lab.check(data, TRIALS, PLAN)
    for store in data["stores"]:
        order = store["order"]
        for c, spec in zip(
            store["cases"], TRIALS[::-1] if store["swap"] else TRIALS, strict=True
        ):
            leg, near, cancel = spec[-3:]
            require((c["leg"], c["near"], c["cancel"]) == (leg, near, cancel))
            visible = {r[0]: r[2] for r in c["screen"]["runs"]}
            require(set(visible) <= set(order))
            if not near:
                a, b = c["link"]["offer"]
                require(c["received"] <= a <= a + leg <= b <= c["built"])
                for sku, (start, end, _) in c["carts"].items():
                    x, y, z, w = c["link"]["trips"][sku]
                    require(
                        c["begin"]
                        <= x
                        <= x + leg
                        <= y
                        <= start
                        <= end
                        <= z
                        <= z + leg
                        <= w
                    )
                continue
            for sku, trip in c["transfers"].items():
                start, end = trip["times"]
                require(start + leg <= end)
                if cancel and sku in order[:2]:
                    require(sku not in visible and start <= trip["changed"] < end)
                    require(
                        trip["status"]
                        == ("revoked" if sku == order[0] else "superseded")
                    )
                elif trip["status"] in ("expired", "timeout"):
                    require(sku not in visible and end >= c["until"] - 1)
                else:
                    require(
                        trip["status"] == "accepted"
                        and (sku not in visible or end <= visible[sku] + c["start"])
                    )
            if cancel:
                require(set(c["transfers"]) == set(order))
    return total


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    if not parser.parse_args().measure:
        print(check(load()), "host placement trials")
        return
    data = {
        "plan": digest(PLAN),
        "stores": [lab.session(s, TRIALS) for s in (False, True)],
    }
    check(data)
    if OUT.exists():
        print("Repeat completed without changing the archive")
        return
    with OUT.open("x") as out:
        json.dump(data, out, separators=(",", ":"), ensure_ascii=False)
    print(digest(OUT))


if __name__ == "__main__":
    main()
