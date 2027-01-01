"""Replay the 45 saved decreases at a private budget. No network or alerts."""

import argparse
import json
import sys
import tempfile
from pathlib import Path

if __package__:
    from . import lantern_peak as watch
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import lantern_peak as watch

DEMO = ["demo", "ShopTrial", 10, "LOC01"]


def replay(folder, budget):
    check = watch.check
    check(watch.number(budget))
    rows = []
    with tempfile.TemporaryDirectory() as temp:
        db = Path(temp) / "demo.db"
        watch.start(db, DEMO, budget, "two")
        last = None
        for i in range(46):
            name = folder / f"{i:02}"
            raw = watch.read(name.with_suffix(".html"))
            price, msg = watch.parse(raw, DEMO, "two")
            total = price["total"]
            response = watch.observe(db, DEMO[0], i + 1, raw)
            if not i:
                check(msg["rev"] == 1 and not response["check"])
            else:
                check(msg["rev"] > last and bool(msg["prior"]))
                stamp, old = msg["prior"][-1]
                check(stamp == msg["rev"] - 1 and old > total)
                check(response["check"] == (total <= budget < old))
                if response["check"]:
                    receipt = watch.decode(watch.read(name.with_suffix(".json")))
                    result = watch.confirm(db, DEMO[0], i + 1, receipt)
                    check(result["matched_krw"] == total)
                    rows.append([msg["rev"], old, total])
            last = msg["rev"]
        watch.stop(db, DEMO[0])
    return {"decreases": 45, "matched": len(rows), "revision_before_after": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("krw", type=int)
    args = parser.parse_args()
    sample = Path(__file__).resolve().parents[1] / "sample" / "decreases"
    try:
        print(json.dumps(replay(sample, args.krw)))
    except (OSError, ValueError, RecursionError):
        parser.error("Use the intact exercise kit and a positive integer budget.")
