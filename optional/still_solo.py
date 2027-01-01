"""Run isolated, independent alert paths with a single public document per read."""

import argparse
import json

from tools.sale_times import require, unique

from . import still_screen as lab
from .fold import digest

PLAN = lab.PLAN.with_name("still-solo-plan.ko.md")
PINS = {
    "a": "ce31761e62b52dfad16ae7195e43cdd9688b1a731760ad542e2c0aa171b81bd4",
    "b": "39a08ba11dfd77f921f8856682ecd9d13dc91782d7e623a15d8bd3f1e3c4e490",
}
MODES = ["item", "pool", "inline", "repair"]


def path(shop):
    require(shop in PINS)
    return lab.OUT.with_name(f"still-solo-{shop}.json")


def check(raw, key):
    require(raw["plan"] == digest(PLAN))
    shop = raw["store"]
    require(shop["orders"] == 0 and shop["swap"] == (key == "b"))
    trials = lab.designs(shop["swap"], True, True)
    require([(c["name"], c["mode"]) for c in shop["cases"]] == trials)
    for i, c in enumerate(shop["cases"]):
        mode = c["mode"]
        early = mode in ("item", "repair")
        anchor = shop["cases"][i - i % 4]
        require(
            c["oracle"] == anchor["oracle"]
            and [v[2] for v in c["samples"]] == [v[2] for v in anchor["samples"]]
        )
        require(len(c["early"]) == c["stored"]["saved"] == (4 if early else 0))
        require(
            len(c["reads"]) == (3 if early else 2)
            and all(r[1] == "json" for r in c["reads"])
        )
        require(
            not (
                set(c["fresh"])
                & {k for k, v in c["status"]["json"].items() if v == "ready"}
            )
        )
        require(not c["fresh"] or mode != "item")
        require(
            not c["replay"] and not c["screen"]["late"] and not c["screen"]["remaining"]
        )
        require(c["writer"]["guests"] == (len(c["fresh"]) if mode == "inline" else 0))
        require(
            c["writer"]["received"]
            <= c["start"]
            <= c["times"]["complete"]
            <= c["writer"]["closed"]
        )
        require(
            c["duration"] == 700 and c["writer"]["closed"] <= c["samples"][-1][0] + 3000
        )
        totals = {sku: total for sku, _, total, _ in c["oracle"]["rows"]}
        seen = set()
        for slot, amount, a, b, n in c["screen"]["runs"]:
            prefix, sku = slot.split(".")
            require(prefix == "single" and sku in shop["interests"] and sku not in seen)
            require(c["name"] != "revoke" or sku != shop["interests"][0])
            require(
                totals[sku]
                and int(totals[sku]) <= 10000
                and amount == f"{int(totals[sku]):,}원"
            )
            require(0 <= a <= b < 700 and n > 0)
            seen.add(sku)
    return shop


def load():
    shops = []
    for k, pin in PINS.items():
        require(digest(path(k)) == pin)
        shops.append(
            check(json.loads(path(k).read_bytes(), object_pairs_hook=unique), k)
        )
    return {"stores": shops}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--measure", choices=tuple(PINS))
    k = p.parse_args().measure
    if not k:
        print(
            sum(len(s["cases"]) for s in load()["stores"]),
            "isolated timed reconnect trials",
        )
        return
    result = {
        "plan": digest(PLAN),
        "store": lab.session(k == "b", short=True, solo=True),
    }
    check(result, k)
    if path(k).exists():
        print("Repeat complete, retained original data")
        return
    with path(k).open("x") as out:
        json.dump(result, out, ensure_ascii=False, separators=(",", ":"))
    print(digest(path(k)))


if __name__ == "__main__":
    main()
