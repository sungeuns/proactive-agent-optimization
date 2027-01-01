"""Audit an exploratory enrollment policy comparison, including terminal gaps."""

import argparse
import json

from tools.sale_times import unique

from . import lantern_latch_pulse_gap_window_overlap_partial_join_run as run
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

FILE = run.FILE
PIN = "f4bd88e6cae332188abfdf61a67a86b83c289c044fbbbb1f006599696057e393"


def check(doc):
    previous = run.audit.read()["retail"]
    exact(doc["sources"], run.sources())
    exact(doc["sample"], {"single": 3, "multiple": 3, "empty": 3})
    totals = doc["totals"]
    exact(
        totals,
        {
            "sections": 4075,
            "watches": 9282,
            "sqlite_replays": 72,
            "target": 302,
            "with_target": 94,
        },
    )
    need(totals["watches"] == previous["source"]["watches"])
    exact(sorted(doc["windows"]), ["2", "8"])
    for k, row in doc["windows"].items():
        initial = previous["windows"][k]
        exact(sorted(row), sorted(run.CASES))
        for arms in row.values():
            exact(sorted(arms), sorted(run.POLICIES))
            opened = arms["opening"]
            for choice, arm in arms.items():
                need(all(type(x) is int and x >= 0 for x in arm.values()))
                need(arm["closed"] <= arm["enrolled"] <= totals["watches"])
                need(arm["enrolled"] == initial["watched"] + arm["late"])
                need(
                    arm["found"]
                    == opened["found"] + arm["additional"]
                    <= totals["target"]
                )
                need(
                    opened["with_found"]
                    <= arm["with_found"]
                    <= min(totals["with_target"], arm["found"])
                )
                if choice == "opening":
                    need(arm["late"] == 0 and arm["found"] <= initial["partial"])
                other = row["continuous"][choice]
                need(
                    arm["enrolled"] == other["enrolled"]
                    and arm["found"] <= other["found"]
                    and other["closed"] == 0
                )
        exact(row["continuous"]["opening"]["found"], initial["partial"])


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
    print(doc["totals"], doc["windows"])
