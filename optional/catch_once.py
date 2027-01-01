"""Check continued discounts after a lost receipt using only local synthetic watches."""

import argparse
import subprocess
from pathlib import Path

from tools.lantern_latch_pulse_gap_window_overlap_run import decode, need, view

from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest

PLAN = "79655238efb307480557562e06b4ba2021c53b4376c40ee8fb0551daae4c9b2f"
PIN = "b3384d774bd9b5228a4532e57016c3c10a9f390effd08f4a4d9c83144695417c"
SCRIPT = ROOT / "optional/catch_once_run.cjs"
FILE = ROOT / "results/measured/catch-once.json"


def sources():
    need(digest((ROOT / "research/catch-once-plan.ko.md").read_bytes()) == PLAN)
    marker = f'PIN = "{PIN}"'.encode()
    code = Path(__file__).read_bytes()
    need(code.count(marker) == 1)
    return {
        "plan": PLAN,
        "replay": digest(code.replace(marker, b'PIN = ""')),
        "browser": digest(SCRIPT.read_bytes()),
        "modules": {
            k: digest((ROOT / f"docs/catch-{k}.js").read_bytes())
            for k in ("seller", "reader", "carry", "surface", "mount", "once")
        },
    }


def read():
    raw = FILE.read_bytes()
    doc = decode(raw)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return doc


def grade(doc):
    exact(doc["sources"], sources())
    exact(sorted(set(doc["templates"].values())), ["98000", "99000", "blank"])
    frames = doc["frames"]
    last = gap = 0
    for start, tiles, end in frames:
        need(last <= start <= end and len(tiles) == 12)
        gap = max(gap, end - last)
        last = end
    need(gap < 180 and frames[0][0] < 200 and last >= 8300)
    log = doc["log"]

    def shown(r, i, at, high, total, both=False):
        exact(r["i"], i)
        exact(r["ticket"], view("review", observed=at, total=total, over_at=high))
        exact(r["status"], ["shown", "shown" if both else "duplicate"])
        need((at - 200) * 1000 <= r["start"] <= r["end"] < (at - 200) * 1000 + 750)

    need(len(log["first"]) == 6)
    for i, r in enumerate(log["first"]):
        shown(r, i, 200, 100, 99000, True)
    for action, index, kind in zip(
        log["removed"], (2, 5), ("dismissed", "withdrawn"), strict=True
    ):
        need(action["i"] == index and 750 <= action["at"] < 1200)
        exact(action["status"], [kind] * 2)
    shown(log["changed"], 3, 201, 100, 98000)
    for i, r in zip((0, 1, 2, 4), log["second"][:-1], strict=True):
        shown(
            r, i, 204, 202 if i == 4 else 100, 99000 if i in (0, 4) else 98000, i == 4
        )
    final = log["second"][-1]
    need(4000 <= final["at"] < 4750)
    exact([final["reader"], *final["status"]], ["withdrawn"] * 3)
    observed = []
    for col in range(12):
        spans = []
        previous = "blank"
        for j, (a, tiles, b) in enumerate(frames):
            value = tiles[col]
            if value != previous and value != "blank":
                spans.append([value, j, j])
            if value != "blank":
                spans[-1][2] = j
            previous = value
        expected = ["99000"]
        if col in (0, 8, 9):
            expected.append("99000")
        if col in (2, 4, 6):
            expected.append("98000")
        exact([s[0] for s in spans], expected)
        lengths = []
        for k, (_, first, end) in enumerate(spans):
            need(first > 0 and end < len(frames) - 1)
            lower = frames[end][0] - frames[first][2]
            if k == 0 and col in (4, 5, 6, 7, 10, 11):
                need(0 < lower < 1500)
            else:
                need(lower >= 3000)
            if k:
                need(frames[first][2] >= (1200 if col == 6 else 4200))
            lengths.append(lower)
        observed.append(lengths)
    return {"samples": len(frames), "longest_gap_ms": gap, "lower_ms": observed}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    args = cli.parse_args()
    if args.measure:
        need(FILE.resolve() == FILE and not FILE.exists())
        doc = decode(
            subprocess.check_output(["node", SCRIPT], cwd=ROOT, timeout=70)
        ) | {"sources": sources()}
        print(grade(doc))
        raw = canonical(doc)
        with FILE.open("xb") as f:
            f.write(raw)
        print(digest(raw))
    else:
        print(grade(read()))
