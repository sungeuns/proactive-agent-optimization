"""At 700ms test whether an already running merchant can serve a deferred read."""

import argparse
import json

from tools.sale_times import require, unique

from . import still_screen as lab
from .fold import digest

PLAN = lab.PLAN.with_name("still-fast-plan.ko.md")
OUT = lab.OUT.with_name("still-fast.json")
PIN = "7d2f9a9f9c4fd2f387d3b3c29368e8fafdc4457a017f4ab1eca92338e84329ee"


def check(data):
    total = lab.check(data, short=True, plan=PLAN)
    for s in data["stores"]:
        require(
            [(c["name"], c["mode"]) for c in s["cases"]] == lab.designs(s["swap"], True)
        )
        for i, c in enumerate(s["cases"]):
            peer = s["cases"][i ^ 1]
            require(
                c["oracle"] == peer["oracle"]
                and [v[2] for v in c["samples"]] == [v[2] for v in peer["samples"]]
            )
            info = c["writer"]
            require(info["guests"] == (len(c["fresh"]) if c["mode"] == "inline" else 0))
            require(
                info["invoked"] <= c["samples"][-1][0] <= info["received"] <= c["start"]
            )
            require(
                max(v[1] for v in c["fresh"].values())
                <= info["closed"]
                <= c["samples"][-1][0] + 3000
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
    if not p.parse_args().measure:
        print(check(load()), "short reconnect trials")
        return
    data = {
        "plan": digest(PLAN),
        "stores": [lab.session(s, short=True) for s in (False, True)],
    }
    check(data)
    if OUT.exists():
        print("Repeat complete, retained original data")
        return
    with OUT.open("x") as out:
        json.dump(data, out, ensure_ascii=False, separators=(",", ":"))
    print(digest(OUT))


if __name__ == "__main__":
    main()
