"""Repeated after-edit checkout and delivery with a fixed minimum transit time."""

import argparse
import json

from tools.sale_times import require, unique

from . import standby as lab
from .fold import digest

OUT = lab.OUT.with_name("standby-lag.json")
PLAN = lab.PLAN.with_name("standby-lag-plan.ko.md")
PIN = "735a8a91d5b9562eb4b2c58d5b9d7376a41d680f26609758829e96fe3f3a8882"
ARMS = [("pool", "json"), ("same", "json"), ("same", "html")]
LEGS = [0, 20, 50]
TRIALS = [
    (800, *ARMS[(k + i + j) % 3], True, LEGS[(i + j) % 3])
    for i in range(3)
    for j in range(3)
    for k in range(3)
]


def check(data):
    total = lab.check(data, TRIALS, PLAN)
    for shop in data["stores"]:
        trials = TRIALS[::-1] if shop["swap"] else TRIALS
        for c, spec in zip(shop["cases"], trials, strict=True):
            leg = spec[-1]
            link = c["link"]
            a, b = link["offer"]
            require(
                c["leg"] == leg and c["received"] <= a <= a + leg <= b <= c["built"]
            )
            for sku, (start, end, _) in c["carts"].items():
                s, t, u, v = link["trips"][sku]
                require(
                    c["begin"] <= s <= s + leg <= t <= start <= end <= u <= u + leg <= v
                )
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
        print(check(load()), "timed delivery trials")
        return
    data = {
        "plan": digest(PLAN),
        "stores": [lab.session(s, TRIALS) for s in (False, True)],
    }
    check(data)
    if OUT.exists():
        print("Repeat completed without changing the archive")
        return
    with OUT.open("x") as f:
        json.dump(data, f, separators=(",", ":"), ensure_ascii=False)
    print(digest(OUT))


if __name__ == "__main__":
    main()
