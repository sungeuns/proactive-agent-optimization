"""Run an offline exercise against saved signal and cart pairs at their recorded times."""

import argparse
import json
import sys
import tempfile
from pathlib import Path

if __package__:
    from . import lantern_tap_watch as watch
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import lantern_tap_watch as watch


def replay(data, budget):
    with tempfile.TemporaryDirectory() as temp:
        db = Path(temp) / "local.db"
        watch.join(db, ["demo", "ShopTrial", 10, "LOC01"], budget)
        matched = []
        for row in data:
            event = row["event"]
            raw = watch.tap.encode(event)
            outcome = watch.receive(db, "demo", raw, row["clock"])
            if outcome["check"]:
                receipt = watch.confirm(db, "demo", row["receipt"], row["clock"])
                matched.append([event["rev"], event["prev"], receipt["matched_krw"]])
            watch.check(
                watch.receive(db, "demo", raw, row["clock"])["decision"] == "duplicate"
            )
        watch.peak.stop(db, "demo")
        return {
            "decreases": len(data) - 1,
            "cart_checks": len(matched),
            "revision_before_after": matched,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("krw", type=int)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    try:
        data = json.loads((root / "sample.json").read_text())
        print(json.dumps(replay(data, args.krw)))
    except (OSError, ValueError, KeyError, RecursionError):
        parser.error("Use the intact kit and a positive integer budget.")
