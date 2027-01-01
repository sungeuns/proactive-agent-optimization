"""Export paired observations from the prespecified receiver panel for pilot.display_cli."""

import argparse
import json
import sys

from optional.woo.receipt_trial import DEADLINE, METHODS, PRIMARY, REPORT, verify
from optional.woo.screen import decode
from pilot.display_cli import compare


def contrasts():
    for m in METHODS:
        yield m, m + "_data"
    for m in METHODS[:-1]:
        for suffix in ("", "_data"):
            yield m + suffix, "guarded" + suffix


def screen_pair(data, left, right, primary, deadline):
    plan = []
    observations = []
    for i, r in enumerate(data["rows"], 1):
        if r["case"] not in primary:
            continue
        entry = {
            "id": f"P{i}",
            "eligible": True,
            "start": r["cart"][int(r["case"] == "later")]["time"],
            "end": deadline,
            "revoked": None,
        }
        plan.append(entry)
        for arm, key in (("A", left), ("B", right)):
            observations.append(
                dict(entry, arm=arm, samples=decode(r["screens"][key]["samples"]))
            )
    return {"plan": plan, "observations": observations, "max_gap": 100}


def study(data, left, right):
    if (left, right) not in contrasts():
        raise ValueError("Compare exactly one change at a time")
    return screen_pair(data, left, right, PRIMARY, DEADLINE)


def pairs(data):
    summary = verify(data)
    results = []
    for left, right in contrasts():
        pair = study(data, left, right)
        stats = compare(json.dumps(pair).encode())
        for key, arm in ((left, "A"), (right, "B")):
            side = stats["arms"][arm]
            if (
                side["single_timely"]["hit"] != summary[key]["success"]
                or side["timely_still_visible_at_or_after_end"] != 0
                or stats["eligible_pairs"] != summary[key]["primary"]
            ):
                raise ValueError("Screen and paired checks disagree")
        results.append(
            {
                "a": left,
                "b": right,
                "bounds": stats["B_minus_A_bounds_pp"],
                "pairs": stats["eligible_single_timely"],
            }
        )
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = {a + "-" + b: (a, b) for a, b in contrasts()}
    parser.add_argument(
        "--export", choices=list(options), help="emit one primary study to stdout"
    )
    args = parser.parse_args()
    data = json.loads(REPORT.read_bytes())
    analyses = pairs(data)
    result = study(data, *options[args.export]) if args.export else analyses
    json.dump(result, sys.stdout, sort_keys=True, separators=(",", ":"))
    print()


if __name__ == "__main__":
    main()
