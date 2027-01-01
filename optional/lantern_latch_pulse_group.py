"""Hypothetical cart checks and grouped notices under the pinned hybrid replay."""

import argparse
import gzip
import hashlib
import json
from itertools import groupby, pairwise

from . import lantern_latch_pulse_hybrid as h
from .lantern_latch_pulse_hybrid import daily, field, raw

OUT = h.OUT.with_name("lantern-latch-pulse-group.json")
PLAN = h.PLAN.with_name("lantern-latch-pulse-group-plan.ko.md")
ORIGINAL_PLAN = "df5b48603851c44dd44705a878f7219535639862433a5ed0773b2df789d97f9e"
ORIGINAL_PIN = "c51d82c52ab07085229e8cd289a19e9db6904d3db79b98cecb1ce5b2f20d45d3"
PLAN_SHA = "7c41d2ea398e7ac0c15174acc166b2cc031cfd640230613308345e22c3f0972b"
PIN = "88e70fd155092f9a4136a8cb7f941ee32fbce9781a5b7e24f058d8324a9a5868"
COUNTS = ("visits", "all", "cached_visits", "conditional", "changed", "dropped")
MODES = ("current", "hybrid")
POST_HOC = ("notices_2", "notices_3", "overflow_2")
CANDIDATES = ("checks", "group_days", "saved", "largest", *POST_HOC)
SCOPE = (
    "Model only. First candidate succeeds. One unlimited notice per seller and "
    "registration cohort per return day. No cart, user, or delivery observations."
)


def need(condition):
    if not condition:
        raise ValueError("Inconsistent replay of grouped candidates")


def empty():
    return {
        case: dict.fromkeys(COUNTS, 0)
        | {mode: dict.fromkeys(CANDIDATES, 0) for mode in MODES}
        for case in h.DAYS
    }


def record(stats, tracks):
    prices, caps, tags, heads, steps, truth = h.catalog(tracks)
    for case, days in h.DAYS.items():
        row = stats[case]
        for last, d in pairwise(days):
            old, new = prices[last], prices[d]
            row["visits"] += 1
            row["all"] += len(old)
            if tags[last] == tags[d]:
                need(old == new)
                row["cached_visits"] += 1
                continue
            row["conditional"] += len(old)
            row["changed"] += sum(old[k] != new[k] for k in old)
            row["dropped"] += sum(old[k] > new[k] for k in old)
            current = {k for k in old if old[k] > caps[k] >= new[k]}
            hybrid = current
            if d - last > 1:
                state = {
                    "prices": old.copy(),
                    "head": heads[last],
                    "caps": caps,
                    "pending": {},
                    "series": h.SERIES,
                }
                for step in steps[last:d]:
                    h.p.changes(state, step)
                need(state["prices"] == new and state["head"] == heads[d])
                hybrid = set(state["pending"])
            need(current <= hybrid == {k for k, n in truth[d].items() if n > last + 1})
            for name, items in (("current", current), ("hybrid", hybrid)):
                group = row[name]
                n = len(items)
                group["checks"] += n
                group["group_days"] += bool(items)
                group["saved"] += max(0, n - 1)
                group["largest"] = max(group["largest"], n)
                group["notices_2"] += (n + 1) // 2
                group["notices_3"] += (n + 2) // 3
                group["overflow_2"] += max(0, n - 2)


def panel(rows, run):
    start, end = map(daily.day_number, raw.WINDOWS[int(run)])
    stats = empty()
    for tracks in field.enroll(daily.products(rows), start, end):
        record(stats, tracks)
    return stats


def metadata(source):
    need(raw.digest(PLAN) == PLAN_SHA)
    return {
        "plan_sha256": PLAN_SHA,
        "hybrid_sha256": h.PIN,
        "daily_sha256": source["daily_sha256"],
        "credit": raw.CREDIT,
        "scope": SCOPE,
        "post_hoc": {
            "original_sha256": ORIGINAL_PIN,
            "scope": "Split all candidates into notices of two or three. Separately count omitted items under a single two-item notice.",
        },
    }


def report():
    source = h.read()
    with gzip.open(raw.CACHE, "rb") as f:
        need(hashlib.file_digest(f, "sha256").hexdigest() == source["daily_sha256"])
    runs = {}
    with gzip.open(raw.CACHE, "rb") as f:
        lines = (s.rstrip(b"\n").split(b"\t") for s in f)
        for k, rows in groupby(lines, key=lambda r: r[0]):
            if k == b"#":
                continue
            run = k.decode()
            need(run in ("1", "2") and run not in runs)
            runs[run] = panel(rows, run)
    doc = metadata(source) | {"runs": runs}
    check(doc)
    return doc


def counts(row, keys):
    need(all(type(row[k]) is int and row[k] >= 0 for k in keys))


def validate(stats, ref):
    need(set(stats) == set(h.DAYS))
    for case, row in stats.items():
        modes = ref["scenarios"][case]
        prior = modes["current"]["updates"]
        need(set(row) == {*COUNTS, *MODES})
        counts(row, COUNTS)
        need(row["visits"] == prior["requests"])
        need(row["all"] == ref["watches"] * (len(h.DAYS[case]) - 1))
        need(row["cached_visits"] == prior["cached"])
        need(row["visits"] - row["cached_visits"] <= row["conditional"])
        need(
            row["current"]["checks"]
            <= row["dropped"]
            <= row["changed"]
            <= row["conditional"]
            <= row["all"] - row["cached_visits"]
        )
        for name in MODES:
            group = row[name]
            need(set(group) == set(CANDIDATES))
            counts(group, CANDIDATES)
            n, days, peak = group["checks"], group["group_days"], group["largest"]
            need(n == modes[name]["scores"]["discovered"] == group["saved"] + days)
            need(
                days <= row["visits"] - row["cached_visits"] and n <= row["conditional"]
            )
            need(n <= peak * days and peak <= min(n, group["saved"] + 1))
            two, three, overflow = (group[k] for k in POST_HOC)
            need(days <= three <= two <= n)
            need(n <= 2 * two <= n + days and n <= 3 * three <= n + 2 * days)
            need(max(0, peak - 2) <= overflow and days <= n - overflow <= 2 * days)
            need(two - days <= overflow <= 2 * (two - days))
            need((three == days) == (peak <= 3))
        need(all(row["current"][key] <= row["hybrid"][key] for key in CANDIDATES))
        if case == "daily":
            need(row["current"] == row["hybrid"])


def check(doc):
    source = h.read()
    history = field.read()
    need(doc == metadata(source) | {"runs": doc["runs"]})
    need(set(doc["runs"]) == set(source["runs"]))
    for run, stats in doc["runs"].items():
        validate(stats, source["runs"][run]["total"])
        controls = history["runs"][run]["total"]["scenarios"]["perfect"]
        need(stats["daily"]["changed"] == controls["delta"]["checks"])
        need(stats["daily"]["dropped"] == controls["fall"]["checks"])
    original = json.loads(daily.canonical(doc))
    del original["post_hoc"]
    original["plan_sha256"] = ORIGINAL_PLAN
    for scenarios in original["runs"].values():
        for row in scenarios.values():
            for mode in MODES:
                for key in POST_HOC:
                    del row[mode][key]
    need(hashlib.sha256(daily.canonical(original)).hexdigest() == ORIGINAL_PIN)


def read():
    body = OUT.read_bytes()
    need(hashlib.sha256(body).hexdigest() == PIN)
    doc = json.loads(body)
    need(body == daily.canonical(doc))
    check(doc)
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    saved = read()
    if args.replay:
        need(saved == report())
    for k, scenarios in saved["runs"].items():
        for name, values in scenarios.items():
            print(k, name, values)
