"""Check the 2 x 3 retail comparison and optionally rerun both local archives."""

import argparse
import json

from tools.sale_times import unique

from . import lantern_latch_pulse_gap_window_overlap_run_trial as trial
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

FILE = trial.FILE
PIN = "028434d4d38cdc9f51c21a7c481f1d43654a2cc8659de5861c8bc42fba437af9"


def count(n):
    need(type(n) is int and n >= 0)


def check_row(meta, delay, row):
    target, reachable = (row["totals"][key] for key in ("target", "reachable"))
    count(target)
    count(reachable)
    need(0 < reachable <= target <= meta["episodes"])
    if delay == 1:
        exact(target, reachable)
    examples = row["examples"]
    exact(sorted(examples), sorted(trial.CASES))
    for n in examples.values():
        count(n)
        need(n <= 3)
    checks = row["checks"]
    expected = sum(examples.values()) * len(range(1, 168, delay)) * 6
    exact(checks["visits"], expected)
    count(checks["reviews"])
    need(checks["reviews"] <= expected)
    methods = row["methods"]
    exact(sorted(methods), sorted(trial.METHODS))
    for arm, (mode, wait) in trial.METHODS.items():
        a = methods[arm]
        exact(sorted(a), ["enrolled", "reviews", "sellers", "unproven", "valid"])
        for n in a.values():
            count(n)
        need(a["enrolled"] <= meta["watches"])
        need(a["valid"] + a["unproven"] == a["reviews"] and a["valid"] <= reachable)
        need(a["sellers"] <= min(meta["sellers"], a["valid"]))
        if mode == "run" or delay == 1:
            need(a["unproven"] == 0)
        if wait:
            before = methods[mode + "_opening"]
            need(all(before[k] <= a[k] for k in a))
    for policy in trial.POLICIES:
        html = methods["html_" + policy]
        run = methods["run_" + policy]
        exact(html, methods["json_" + policy])
        exact(html["enrolled"], run["enrolled"])
        need(html["valid"] <= run["valid"] and html["sellers"] <= run["sellers"])
        if delay == 1:
            exact(run, html)
    baseline = methods["html_opening"]["valid"]
    offered = methods["run_opening"]["valid"]
    waiting = methods["html_waiting"]["valid"]
    both = methods["run_waiting"]["valid"]
    exact(
        row["effects"],
        {
            "seller_opening": offered - baseline,
            "seller_waiting": both - waiting,
            "wait_current": waiting - baseline,
            "wait_history": both - offered,
            "interaction": (both - waiting) - (offered - baseline),
        },
    )
    need(row["effects"]["interaction"] >= 0)


def check(doc):
    exact(doc["sources"], trial.sources())
    exact(sorted(doc["panels"]), ["2014", "2015"])
    for year, panel in doc["panels"].items():
        meta = panel["meta"]
        n = 35830 if year == "2014" else 13732
        exact(meta["registered"], n)
        need(meta["valid"] == meta["watches"] == n and meta["hours"] == 168 * n)
        need(meta["missing"] == meta["previous_missing"] + meta["fee_mismatch"])
        need(meta["episodes"] <= meta["pairs"] <= meta["hours"] - meta["missing"])
        if year == "2015":
            exact(meta, trial.data.second.read()["anchor_only"]["primary"]["source"])
        results = panel["delays"]
        exact(sorted(results), ["1", "2", "3"])
        for delay, entry in results.items():
            check_row(meta, int(delay), entry)
            exact(entry["totals"]["target"], results["1"]["totals"]["target"])
            exact(
                entry["methods"]["html_opening"]["enrolled"],
                results["1"]["methods"]["html_opening"]["enrolled"],
            )


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    check(doc)
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    doc = read()
    if args.replay:
        exact(trial.collect(), doc)
    for year, panel in doc["panels"].items():
        row = panel["delays"]["2"]
        print(year, row["totals"], row["effects"])
