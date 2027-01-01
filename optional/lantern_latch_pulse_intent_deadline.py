"""Descriptive sensitivity of recorded screen successes to a hypothetical wait.

Shift verification and display together, leaving each sale deadline fixed.
No confirmation was timed. The asynchronous relay needs no interactive prompt.
"""

import json
from collections import Counter

from . import lantern_latch_pulse_relay_trial as relay
from . import lantern_latch_pulse_screen_trial as screen
from .lantern_forecast_trial import exact

WAITS_S = (0, 1, 3, 5, 10, 15, 30)
RESERVE_MS = screen.run.gate.MARGIN


def window(deadline, cleared, notified):
    """Exclusive limits for a shifted disappearance and for both original checks."""
    clearance = deadline - cleared
    return clearance, min(clearance, deadline - notified - RESERVE_MS)


def summarize(counts, windows):
    """Count each successful item once, retaining initial misses in the denominator."""
    observed = counts["single"]
    exact(len(windows), observed)
    exact(observed + counts["missed"], counts["eligible"])
    exact(all(0 < guarded <= clear for clear, guarded in windows), True)

    def sensitivity(limits):
        return {
            "window_ms": sorted(limits),
            "on_time": [
                sum(wait * 1000 < limit for limit in limits) for wait in WAITS_S
            ],
        }

    return {
        "eligible": counts["eligible"],
        "observed": observed,
        "missed": counts["missed"],
        "unknown_frames": counts["unknown_frames"],
        "clearance": sensitivity([clear for clear, _ in windows]),
        "with_reserve": sensitivity([guarded for _, guarded in windows]),
    }


def screen_summary():
    doc = screen.read()
    grade = screen.grade(doc)
    windows = {arm: [] for arm in screen.ARMS}
    for row in doc["rows"]:
        live = {sku: cart[1]["total"] for sku, cart in row["carts"].items()}
        for arm, panel in row["arms"].items():
            # In these pinned trials every submitted item was a measured success.
            # Refuse to infer missing timestamps from a submission alone.
            cards = panel["first"][1]["cards"]
            counts = grade["by_case"][row["case"]][arm]
            exact(len(cards), counts["single"])
            if not cards:
                continue
            spans, _, _ = screen.periods(
                panel["samples"], panel["first"][0], panel["retry"][0], live
            )
            for sku, _, _ in cards:
                (span,) = spans[sku]
                windows[arm].append(
                    window(row["deadline"], span["cleared"], panel["notify"][0]["at"])
                )
    return {arm: summarize(grade["arms"][arm], windows[arm]) for arm in screen.ARMS}


def relay_summary(repeat):
    doc = relay.read(repeat)
    views = relay.grade(doc)["views"]
    deadlines = doc["rows"][1]["edit"][1]["until"]
    counts, windows = Counter(), []
    for slot, score in views.items():
        counts.update(
            {k: score[k] for k in ("eligible", "single", "missed", "unknown_frames")}
        )
        margins = score["cleared_margin_ms"]
        exact(len(margins), score["single"])
        notified = doc["views"][slot]["notify"][0]["at"]
        for sku, margin in margins.items():
            end = deadlines[sku]
            windows.append(window(end, end - margin, notified))
    return summarize(counts, windows)


def report():
    return {
        "analysis": "fixed_wait_counterfactual",
        "waits_s": WAITS_S,
        "reserve_ms": RESERVE_MS,
        "screen": screen_summary(),
        "relay": relay_summary(False),
        "relay_repeat": relay_summary(True),
    }


if __name__ == "__main__":
    print(json.dumps(report()))
