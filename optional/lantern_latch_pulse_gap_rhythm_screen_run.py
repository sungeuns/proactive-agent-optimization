"""Run a fixed vs prior-history clock crossed with two merchant HTML representations."""

import sys
from datetime import datetime
from unittest.mock import patch

from tools import lantern_latch_pulse_gap_rhythm as rhythm

from . import lantern_latch_pulse_gap_board as csv
from . import lantern_latch_pulse_pace_screen_run as lab
from .lantern_forecast_trial import canonical

old, rec, need = lab.old, lab.rec, lab.need
SKUS, CAPS, SERIES = lab.SKUS, lab.CAPS, lab.SERIES
H, A, B, AB = lab.H, lab.A, lab.B, lab.AB
ARMS = ("fixed_current", "fixed_history", "learned_current", "learned_history")
FILE = old.ROOT / "results/measured/lantern-latch-pulse-gap-rhythm-screen.json"
BASE_SOURCES = lab.sources
SLOTS = ("08:30", "12:30", "18:30")
TRAINING = (
    *[
        (f"{key}_{h}", h, path, "none")
        for key, path in (
            ("am", (H, A, H, H)),
            ("pm", (H, H, H, A)),
            ("noon", (H, H, A, H)),
            ("back_noon", (A, H, A, A)),
            ("back_pm", (A, H, H, A)),
        )
        for h in (8, 18)
    ],
    ("long", 8, (H, A, A, A), "none"),
    ("both", 18, (H, H, H, AB), "none"),
    ("different", 18, (H, A, H, B), "none"),
    ("stable", 18, (A, A, A, A), "none"),
    ("empty", None, (H, H, A, H), "none"),
    *[
        (k, 18, (H, H, H, A), k)
        for k in ("price", "stock", "denied", "withdraw", "expired")
    ],
)
CASES = tuple((key, path, fault) for key, _, path, fault in TRAINING)


def sources():
    return BASE_SOURCES() | {
        path: old.base.digest((old.ROOT / path).read_bytes())
        for path in (
            "tools/lantern_latch_pulse_gap.py",
            "tools/lantern_latch_pulse_gap_rhythm.py",
            "tools/lantern_latch_pulse_gap_events.py",
            "research/lantern-latch-pulse-gap-rhythm-screen-plan.ko.md",
            "optional/lantern_latch_pulse_gap_board.py",
            "optional/lantern_latch_pulse_gap_rhythm_screen_run.py",
        )
    }


def training(hour):
    def stamp(day, h=0):
        return datetime(2025, 1, day, h, tzinfo=rhythm.KST)

    prices = {"P": 102000}
    edits = [rhythm.journal.HEADER.decode()]
    if hour is not None:
        for day in (2, 9, 16, 23):
            for h, a, b in ((hour, 102000, 99000), (hour + 1, 99000, 102000)):
                edits.append(
                    f"{len(edits)},{stamp(day, h).isoformat()},P,{a} KRW,{b} KRW"
                )
    raw = ("\n".join(edits) + "\n").encode()
    return rhythm.hours(
        1,
        len(edits) - 1,
        csv.sheet(prices, stamp(1)),
        raw,
        csv.sheet(prices, stamp(29)),
    )


def run_case(site, workers, screens, i, name, scenario, fault):
    advice = training(TRAINING[i][1])
    slot = SLOTS.index(advice["daily_kst"][0]) + 2
    host = site.dir / f"merchant-{i}.db"
    locations = {}
    for j, arm in enumerate(ARMS):
        idx = (i + j) % 4
        locations[arm] = (site.dir / f"private-{i}-{arm}.db", screens[idx], idx)
    rows = []
    for t, prices in enumerate(scenario, 1):
        if rows:
            old.until(rows[-1]["edit"][1]["at"] // 1000 * 1000 + 1001)
        record = rec(old.shop.edit, site, prices)
        edit = record[1]
        full = lab.p.publish(host, SERIES, old.csv(edit))
        at = edit["at"] // 1000 * 1000
        chosen = [
            k for k in ARMS if t == 1 or t == (slot if k.startswith("learned") else 3)
        ]
        row = {
            "edit": record,
            "publication": full,
            "sync": {
                k: lab.receive(
                    host,
                    locations[k][0],
                    "current_html" if k.endswith("_current") else "history_html",
                    t,
                    at,
                )
                for k in chosen
            },
        }
        if t > 1:
            row.update(
                lab.check_tick(
                    site,
                    workers,
                    locations,
                    chosen,
                    t,
                    edit,
                    fault if t == 4 else "none",
                )
            )
        rows.append(row)
    print(name, slot, flush=True)
    return {"case": name, "advice": advice, "steps": rows}


def measure():
    with patch.multiple(
        lab, ARMS=ARMS, CASES=CASES, run_case=run_case, sources=sources
    ):
        return lab.measure()


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and not FILE.exists())
    result = measure()
    with FILE.open("xb") as out:
        out.write(canonical(result))
