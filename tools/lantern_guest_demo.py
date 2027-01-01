"""Rehearse a group of private thresholds with captured guest checks on a frozen clock."""

import argparse
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

if __package__:
    from . import lantern_guest as guest
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import lantern_guest as guest


def replay(rows, limits):
    guest.check(1 <= len(limits) <= 100)
    with tempfile.TemporaryDirectory() as temp:
        paths = [Path(temp) / f"{j}.db" for j in range(len(limits))]
        for path, limit in zip(paths, limits, strict=True):
            guest.join(path, ["demo", "ShopTrial", 10, "LOC01"], limit)
        hits = [[] for _ in limits]
        proofs = needed = 0
        for stamp, data in rows:
            with (
                patch.object(guest, "now", return_value=stamp),
                patch.object(guest.watch.time, "time", return_value=stamp / 1000),
            ):
                report = guest.process(paths, "demo", data)
                again = guest.process(paths, "demo", data)
            guest.check(not report["held"] and not again["held"] and not again["ready"])
            for item in report["ready"]:
                hits[item["slot"]].append([report["seq"], item["sample_krw"]])
            proofs += int(data["sample"] is not None)
            needed += int(bool(report["ready"]))
        for path in paths:
            guest.peak.stop(path, "demo")
    return {
        "offline": True,
        "seller_checks": proofs,
        "if_grouped_on_demand": needed,
        "if_individual": sum(map(len, hits)),
        "matches_by_slot": hits,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("limits", type=int, nargs="+")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    try:
        print(
            json.dumps(
                replay(
                    json.loads((root / "guest-sample.json").read_text()), args.limits
                )
            )
        )
    except (*guest.ERRORS, KeyError, TypeError):
        parser.error(
            "Use the intact offline example with one to 100 positive KRW amounts."
        )
