"""Keep a failed cohort transfer distinct from the relaxed observational check."""

import argparse
import json

from tools.sale_times import unique

from . import lantern_latch_pulse_gap_window_overlap_partial_second_run as run
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

FILE = run.FILE
PIN = "843bca1f0bc178adbeea29b44a9b5f440b253c38f173780f7e4ecdec541e0ea4"


def check(doc):
    exact(doc["sources"], run.sources())
    diag = doc["coverage"]
    locked, extra = doc["locked"], doc["anchor_only"]
    a, b = (p["primary"]["source"] for p in (locked, extra))
    for k in ("rows", "products", "anchors", "valid"):
        exact(a[k], b[k])
    exact(
        [a["rows"], a["products"], a["anchors"], a["valid"], a["registered"]],
        [20740268, 987, 13933, 13732, 0],
    )
    need(0 <= diag["blank_hours"] <= 672 and 0 <= diag["at_end"] <= a["valid"])
    need(0 <= diag["maximum"] <= 672 - diag["blank_hours"])
    need((diag["maximum"] >= 504) == (diag["sufficient"] > 0))
    need(diag["sufficient"] + diag["at_end"] <= a["valid"])
    exact(b["registered"], b["valid"])
    for case in (locked, extra):
        meta = case["primary"]["source"]
        e = case["enrollment"]
        total = e["totals"]
        need(
            total["watches"] == meta["registered"] == meta["watches"]
            and total["target"] <= meta["episodes"]
        )
        need(total["with_target"] <= total["sections"])
        need(case["verified"] == 4 * total["with_target"])
        need(total["sqlite_replays"] == sum(e["sample"].values()) * 8)
        for k in ("2", "8"):
            row = e["windows"][k]
            first = case["primary"]["windows"][k]
            need(first["partial"] == row["continuous"]["opening"]["found"])
            need(first["target"] <= total["target"])
            need(
                first["groups"]["100"]["strict"] + first["groups"]["100"]["gained"]
                == first["partial"]
            )
            for arms in row.values():
                for policy, result in arms.items():
                    need(all(type(x) is int and x >= 0 for x in result.values()))
                    need(
                        result["found"]
                        == arms["opening"]["found"] + result["additional"]
                        <= total["target"]
                    )
                    need(
                        result["with_found"]
                        <= min(result["found"], total["with_target"])
                    )
                    need(result["closed"] <= result["enrolled"] <= total["watches"])
                    need(result["enrolled"] == first["watched"] + result["late"])
                    other = row["continuous"][policy]
                    need(
                        other["enrolled"] == result["enrolled"]
                        and other["found"] >= result["found"]
                        and other["closed"] == 0
                    )
    exact(locked["enrollment"]["totals"]["target"], 0)


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    check(doc)
    return doc


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    doc = read()
    if args.replay:
        exact(run.collect(), doc)
    print(
        "2015 · fixed selection unavailable",
        doc["coverage"],
        "anchor-only diagnostic",
        doc["anchor_only"]["enrollment"]["totals"],
    )
