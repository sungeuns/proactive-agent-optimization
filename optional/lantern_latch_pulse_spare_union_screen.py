"""Verify paired screen outcomes, equal inputs, and actual versus assumed origins."""

import json
import struct
from unittest.mock import patch

from tools.sale_times import unique

from . import lantern_latch_pulse_spare_ab_screen as ab
from . import lantern_latch_pulse_spare_union_run as run
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

lab = ab.lab
ARMS = ("current_html", "pair_int", "union_int", "tail4")
FILE = run.FILE
PIN = "8255dbd47d0feb7ddf820ffe1b2734712b50456843e4bcdfc5a4cd6153778de2"


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and raw == canonical(doc))
    return doc


def pending(boards, arm, after):
    if arm == "tail4":
        return lab.s.pending(boards)
    if arm == "union_int":
        return ab.pending(boards, "current_html", after) | ab.pending(
            boards, "pair_int", after
        )
    return ab.pending(boards, arm, after)


def body(boards, arm, after, heads, changes, at, deadline):
    t = len(boards)
    if arm != "tail4":
        return ab.body(
            boards,
            "pair_int" if arm == "union_int" else arm,
            after,
            heads,
            changes,
            at,
            deadline,
        )
    if t == 1:
        return ab.body(boards, "current_int", after, heads, changes, at, deadline)
    book = run.lab.tail.Window(2, 4)
    for i, row in enumerate(boards, 1):
        raw = book.push(i, tuple(row[k] for k in run.SKUS))
    return struct.pack(">QQ", at, deadline) + (raw or bytes((ord("W"), t, 2, 4, 0)))


def grade(doc):
    for case, (_, path, omit, _) in zip(doc["cases"], run.CASES, strict=True):
        exact(omit, tuple(range(2, len(path))))
        for t, step in enumerate(case["steps"], 1):
            exact(sorted(step["sync"]), sorted(ARMS) if t in (1, len(path)) else [])
            exact(step["wire"]["pair_int"], step["wire"]["union_int"])
    with patch.multiple(lab, run=run, ARMS=ARMS, body=body, pending=pending):
        report = lab.grade(doc)
    shown = {arm: set() for arm in ARMS}
    for case in doc["cases"]:
        counts = report["cases"][case["case"]]
        for arm in ARMS:
            row = counts[arm]
            hits = ab.timely(case, arm)
            exact(len(hits), row["original_deadline"])
            shown[arm].update(hits)
            steps = case["steps"]
            wire = [step["wire"][arm] for step in steps[1:]]
            row["raw"] = sum(w["raw"] for w in wire)
            row["received_body"] = min(wire[-1]["raw"], wire[-1]["gzip"])
            row["original_missed"] = row["eligible"] - len(hits)
            # The label on a snapshot can coincide with the true start by
            # chance. Count only original-deadline hits with direct evidence.
            if arm == "tail4":
                proven = len(hits)
            elif arm == "current_html":
                proven = len(hits) if len(steps) == 2 else 0
            else:
                proven = sum(start == len(steps) for _, _, start in hits)
            row["proven_start"] = proven
            need(proven <= row["correct_start"] <= row["single"] <= row["reachable"])
            for key in ("raw", "received_body", "original_missed", "proven_start"):
                report["arms"][arm][key] += row[key]
    report["paired"] = {}
    for arm in ("current_html", "pair_int", "tail4"):
        base = shown[arm]
        union = shown["union_int"]
        report["paired"][arm] = {
            "both": len(base & union),
            "only_union": len(union - base),
            "only_control": len(base - union),
            "neither": report["arms"][arm]["eligible"] - len(base | union),
        }
    return report


if __name__ == "__main__":
    print(
        json.dumps(
            {k: v for k, v in grade(read()).items() if k != "cases"}, sort_keys=True
        )
    )
