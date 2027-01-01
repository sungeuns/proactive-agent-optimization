"""Verify the two anonymous weekly panels or regenerate from local archives."""

import argparse
import json

from tools.sale_times import unique

from . import lantern_latch_pulse_gap_window_overlap_partial_run as run
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

PIN = "a1590be2932bccd169ce597a893cb474c724a6fb07afb74fb4ad027a996803cb"
FILE = run.FILE
N = run.data.HOURS


def check(doc):
    exact(sorted(doc), ["diesel", "retail", "sources"])
    exact(doc["sources"], run.attribution())
    for name in ("diesel", "retail"):
        source = doc[name]["source"]
        need(all(type(n) is int and n >= 0 for n in source.values()))
        need(source["hours"] == N * source["watches"])
        need(
            0
            < source["episodes"]
            <= source["pairs"]
            <= source["hours"] - source["missing"] - source["returns"]
        )
        if name == "retail":
            exact(
                [
                    source[key]
                    for key in (
                        "registered",
                        "previous_missing",
                        "previous_pairs",
                        "previous_episodes",
                    )
                ],
                [9282, 651900, 656208, 350],
            )
            need(
                source["missing"] == source["previous_missing"] + source["fee_mismatch"]
            )
        else:
            need(source["shops"] == 16 and source["station_weeks"] == 67377)
        windows = doc[name]["windows"]
        exact(sorted(windows), sorted(map(str, run.LENGTHS)))
        prev = None
        for k in run.LENGTHS:
            row = windows[str(k)]
            need(
                all(
                    type(v) is int and v >= 0
                    for key, v in row.items()
                    if key != "groups"
                )
            )
            need(
                row["partial"] + row["absent_loss"] + row["return_loss"]
                == row["target"]
                <= source["episodes"]
            )
            need(0 < row["sections"] <= row["watched"] <= source["watches"])
            need(row["no_visible"] <= row["sections"] * (N - 2))
            if k == 2:
                need(row["absent_loss"] == 0)
            if prev:
                for key in ("watched", "sections", "target"):
                    exact(row[key], prev[key])
                need(
                    row["partial"] <= prev["partial"]
                    and row["no_visible"] >= prev["no_visible"]
                )
            groups = row["groups"]
            exact(sorted(groups), sorted(map(str, run.SIZES)))
            last = row["partial"]
            for n in run.SIZES:
                group = groups[str(n)]
                need(all(type(v) is int and v >= 0 for v in group.values()))
                need(group["groups"] <= row["watched"] <= n * group["groups"])
                need(group["incomplete"] <= group["groups"] * (N - 2))
                need(
                    group["strict"] <= last
                    and group["strict"] + group["gained"] == row["partial"]
                )
                if prev:
                    before = prev["groups"][str(n)]
                    need(
                        before["groups"] == group["groups"]
                        and before["strict"] >= group["strict"]
                        and before["incomplete"] <= group["incomplete"]
                    )
                last = group["strict"]
            need(
                groups["1"]["gained"] == 0
                and groups["500"]["groups"] == row["sections"]
            )
            need(row["no_visible"] <= groups["500"]["incomplete"])
            prev = row


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    check(doc)
    return doc


def display():
    doc = read()
    return {name: doc[name]["windows"] for name in ("diesel", "retail")}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    frozen = read()
    if args.replay:
        exact(run.collect(), frozen)
    for name, rows in display().items():
        print(
            name, rows["8"]["groups"]["100"], rows["8"]["partial"], rows["8"]["target"]
        )
