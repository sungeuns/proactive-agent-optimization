"""Score the content-by-encoding trial against Woo edits, quotes and pixels."""

import json
import struct
from unittest.mock import patch

from tools.sale_times import unique

from . import lantern_latch_pulse_spare_ab_run as run
from . import lantern_latch_pulse_tail_screen as lab
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

FILE = run.FILE
PIN = "4c9d4c0cae44e52878d6ad07056ba228c934147e5d2a7d987c48203bbdaf3ebb"
ARMS = ("current_html", "current_int", "pair_html", "pair_int")


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and raw == canonical(doc))
    return doc


def pending(boards, arm, after):
    if len(boards) == 1:
        return {}
    # The receiver knows the price at registration, but no hidden edits.
    prior = boards[-2] if arm.startswith("pair") else boards[after - 1]
    now = boards[-1]
    return {
        k: {"origin": len(boards), "through": len(boards), "total": now[k]}
        for k in lab.s.SKUS
        if prior[k] > lab.s.CAP >= now[k]
    }


def body(boards, arm, after, heads, changes, at, deadline):
    seq = len(boards)
    need(after == int(seq > 1))
    before = boards[-2] if seq > 1 and arm.startswith("pair") else None
    raw = run.encode(arm, seq, before, boards[-1])
    exact(run.decode(arm, seq, raw), (before, boards[-1]))
    return struct.pack(">QQ", at, deadline) + raw


def timely(case, arm):
    """Compare item-origin sets, not only arm totals. Only final reviews can show."""
    steps = case["steps"]
    boards = [
        {k: sum(v[:2]) for k, v in step["edit"][1]["items"].items()} for step in steps
    ]
    live = {k: quote[1]["total"] for k, quote in steps[-1]["carts"].items()}
    panel = steps[-1]["screens"][arm]
    spans, _, unknown = lab.s.periods(
        panel["samples"], panel["first"][0], panel["retry"][0], live
    )
    hits = set()
    active = lab.s.pending(boards)
    for sku, _, _ in panel["first"][1]["cards"]:
        origin = active[sku]["origin"]
        deadline = steps[origin - 1]["edit"][1]["until"]
        if lab.s.score(spans[sku], deadline, True, True, unknown)["single"]:
            hits.add((case["case"], sku, origin))
    return hits


def grade(doc):
    for case, (_, prices, omit, _) in zip(doc["cases"], run.CASES, strict=True):
        exact(omit, tuple(range(2, len(prices))))
        for seq, step in enumerate(case["steps"], 1):
            exact(sorted(step["sync"]), sorted(ARMS) if seq in (1, len(prices)) else [])
    # Reuse the independent cart, original-deadline and sampled-pixel scorer.
    with patch.multiple(lab, run=run, ARMS=ARMS, body=body, pending=pending):
        report = lab.grade(doc)
    shown = {arm: set() for arm in ARMS}
    for case in doc["cases"]:
        counts = report["cases"][case["case"]]
        for arm in ARMS:
            row = counts[arm]
            matched = timely(case, arm)
            exact(len(matched), row["original_deadline"])
            shown[arm].update(matched)
            wire = [step["wire"][arm] for step in case["steps"][1:]]
            row["raw"] = sum(w["raw"] for w in wire)
            row["received_body"] = min(wire[-1]["raw"], wire[-1]["gzip"])
            row["original_missed"] = row["eligible"] - row["original_deadline"]
            need(
                row["correct_start"]
                <= row["original_deadline"]
                <= row["single"]
                <= row["reachable"]
            )
            need(row["received_body"] <= row["body"] <= row["raw"])
            for key in ("raw", "received_body", "original_missed"):
                report["arms"][arm][key] += row[key]
    report["paired"] = {}
    for a, b in (
        ("current_html", "current_int"),
        ("pair_html", "pair_int"),
        ("current_html", "pair_html"),
        ("current_int", "pair_int"),
    ):
        report["paired"][a + "__" + b] = {
            "both": len(shown[a] & shown[b]),
            "first_only": len(shown[a] - shown[b]),
            "second_only": len(shown[b] - shown[a]),
            "neither": report["arms"][a]["eligible"] - len(shown[a] | shown[b]),
        }
    return report


if __name__ == "__main__":
    print(
        json.dumps(
            {k: v for k, v in grade(read()).items() if k != "cases"}, sort_keys=True
        )
    )
