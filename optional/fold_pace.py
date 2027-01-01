"""Check real local event chunks and report size under deliberate delivery loss."""

import argparse
import json

from tools.sale_times import require

from .fold import OUT as prior
from .fold import PLAN as original
from .fold import digest, session

CASES = {"paced": 1500, "long": 2000, "slow": 1200, "lost": 1200}
PATHS = {
    k: (
        ["hb", "jb", "pb", "xb"] if k in ("paced", "long") else ["js", "j3", "j5", "jb"]
    )
    for k in CASES
}
OUT = prior.with_name("fold-pace.json")
PLAN = original.with_name("fold-pace-plan.ko.md")
PIN = "f894326da74693d38e43832eabdcb4a26a1fb6827a1d16df4ff7e8c4eab6fdb5"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", action="store_true")
    args = parser.parse_args()
    if args.capture:
        require(not OUT.exists())
        result = {
            "plan": digest(PLAN),
            "stores": [session(order, CASES, PATHS) for order in (False, True)],
        }
        with OUT.open("x") as f:
            json.dump(result, f, separators=(",", ":"), ensure_ascii=False)
            f.write("\n")
    require(args.capture or digest(OUT) == PIN)
    print(digest(OUT))


if __name__ == "__main__":
    main()
