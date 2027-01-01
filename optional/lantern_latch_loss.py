"""Verify saved notifications and acknowledgements after controlled local loss."""

import json
from collections import Counter

from . import lantern_latch_repeat as replay
from .lantern_latch_recall import (
    PANELS,
    ROOT,
    base,
    canonical,
    closing,
    exact,
    load,
    need,
    verify,
)

FILE = ROOT / "results/measured/lantern-latch-repeat.json"
PIN = "c87ac9962f52825fac5962cc704f7913695e5c52b520505249ff7ad64709deb9"


def read():
    raw = FILE.read_bytes()
    need(base.digest(raw) == PIN)
    doc = json.loads(raw)
    need(raw == canonical(doc))
    return doc


def evaluate(doc):
    exact(doc["sources"], replay.sources())
    prior = load(True)
    verify(prior, True)
    exact(len(doc["templates"]), 4)
    for palette in doc["templates"]:
        exact(sorted(palette.values()), sorted([*PANELS, "blank"]))
    totals = {name: Counter() for name in replay.MODES}
    waits = []
    last = 0
    for i, (case, record) in enumerate(
        zip(prior["cases"], doc["records"], strict=True)
    ):
        start = record["start"]
        need(start >= last)
        saved = case["edit"][1]["done"]
        marker = start + saved - min(a["sent"] for a in case["arms"].values())
        exact(record["marker"], marker)
        due = marker + case["pulse"] - saved
        first, again = record["first"], record["again"]
        need(
            due <= first <= due + 50
            and first + replay.DELAY <= again <= first + replay.DELAY + 50
        )
        waits.append(again - first)
        exact(sorted(record["arms"]), sorted(replay.MODES))
        changed = case["map"]["cancel"]
        for j, name in enumerate(replay.MODES):
            arm = record["arms"][name]
            exact(arm["screen"], (j - i) % 4)
            need(start <= arm["sent"] <= start + 50)
            exact(arm["copies"], [2, 1, 0, 0][j])
            cancel = changed and j < 2
            _, end, gap = closing(
                arm, marker, first if j == 0 else again, start + 1400, cancel
            )
            stats = totals[name]
            if changed:
                stats.update(ms=end, changed=1)
            else:
                stats.update(unchanged=1, early=int("close" in arm))
            stats["gap"] = max(stats["gap"], gap)
            last = max(last, arm["samples"][-1][2])
    return {"delays": waits, "costs": {k: dict(v) for k, v in totals.items()}}


if __name__ == "__main__":
    print(evaluate(read()))
