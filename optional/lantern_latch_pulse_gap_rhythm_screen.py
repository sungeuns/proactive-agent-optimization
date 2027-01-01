"""Grade clocks against only the earlier, known training hours and the common cart."""

import json

from tools.sale_times import unique

from . import lantern_latch_pulse_gap_rhythm_screen_run as run
from . import lantern_latch_pulse_pace_screen as lab
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

FILE = run.FILE
PIN = "1cb439a9561a045551f89ca219835ff95cc614dd277c564e87337357b32a1f0d"
PLAN = "4ab206e12bda52c1df639c22541b16865105a4bb9f1ec18b3f216ea3e8c5591c"
ARMS = ("fixed_current", "fixed_history", "learned_current", "learned_history")


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and raw == canonical(doc))
    return doc


def visits(name, advice):
    empty = name == "empty"
    morning = name.endswith("_8") or name == "long"
    slot = 3 if empty else 2 if morning else 4
    exact(
        advice,
        {
            "status": "hours",
            "through": "2025-01-29T00:00:00+09:00",
            "history_seconds": 28 * 86400,
            "samples": 0 if empty else 4,
            "past_within_3h": 0 if empty else 4,
            "basis": "catalog_drops",
            "fallback": empty,
            "scheduled": False,
            "sent": False,
            "may_display": False,
            "daily_kst": [{2: "08:30", 3: "12:30", 4: "18:30"}[slot]],
        },
    )
    return dict(zip(ARMS, (3, 3, slot, slot), strict=True))


def grade(doc):
    exact(
        doc["sources"]["research/lantern-latch-pulse-gap-rhythm-screen-plan.ko.md"],
        PLAN,
    )
    need(len({row["case"] for row in doc["cases"]}) == 20)
    return lab.grade(doc, source=run, arms=ARMS, clock=visits)


if __name__ == "__main__":
    print(
        json.dumps(
            {k: v for k, v in grade(read()).items() if k != "cases"}, sort_keys=True
        )
    )
