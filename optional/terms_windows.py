"""Enumerate synthetic offer offsets against two archived local guest price paths."""

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "results/woo-terms-signal.json"
REPORT = ROOT / "results/terms-windows.json"
DURATIONS = (1, 2, 3, 4, 5, 10)
GAPS = (0, 1, 2, 5)
PHASES = {
    "pulse": (0,),
    "revision": (0,),
    "scoped": (0,),
    "fixed": range(2, 27),
    "periodic": range(4),
    "always": (0,),
}


def totals():
    """Borrow only the four observed values, with no prediction of their frequency."""
    values = {}
    for trial in json.loads(SOURCE.read_bytes())["trials"]:
        by_state = {False: set(), True: set()}
        for sample in trial["samples"][1:27]:
            by_state[sample["settings"]["before_coupon"]].add(sample["oracle"]["total"])
        (before,), (during,) = by_state[False], by_state[True]
        values[trial["amount"]] = (before, during)
    if values != {100000: (105000, 90000), 99999: (104999, 104999)}:
        raise ValueError("Unexpected reference carts")
    return values


def observations(start, length, gap, noise):
    """Settings delivery can fail independently of price and guest cart access.

    During a gap the reader still sees the previous tag, without a loss indicator.
    A separate zone may change on step 2 without affecting these shoppers.
    """
    previous = (False, False)
    revision = 0
    visible = (revision, False)
    for step in range(1, 27):
        active = start <= step < start + length
        state = (active, noise and step >= 2)
        changed = state != previous
        revision += int(changed)
        previous = state
        received = not (start <= step < start + gap)
        if received:
            visible = (revision, state[0])
        yield step, received and changed, *visible


def confirm(events, method, phase, cart):
    """The only price source here is a fresh simulated cart after choosing to check."""
    prior = None
    count = 0
    for step, pulse, version, scope in events:
        key = scope if method == "scoped" else version
        if step == 1 or method == "always":
            check = True
        elif method == "periodic":
            check = step % 4 == phase
        elif method == "fixed":
            check = step == phase
        elif method == "pulse":
            check = pulse
        elif method in ("revision", "scoped"):
            check = key is not None and prior != key
        else:
            raise ValueError("Unknown method")
        if check:
            count += 1
            if cart(step) <= 100000:
                return count, step
            prior = key
            if count == 2 and method not in ("periodic", "always"):
                break
    return count, None


def cell(values, length, gap, noise):
    # Reserve the second observation for a separate zone change in the noisy arm.
    starts = range(3 if noise else 2, 28 - length)
    cases = [(t, tuple(observations(t, length, gap, noise))) for t in starts]
    out = {}
    for method, phases in PHASES.items():
        by_phase = []
        positive_carts = negative_carts = incorrect = delay = 0
        for phase in phases:
            hits = 0
            for start, events in cases:
                for amount, pair in values.items():

                    def cart(step, start=start, pair=pair):
                        return pair[int(start <= step < start + length)]

                    count, when = confirm(events, method, phase, cart)
                    if amount == 100000:
                        positive_carts += count
                        if when is not None:
                            if not start <= when < start + length:
                                raise ValueError("Confirmation outside window")
                            hits += 1
                            delay += when - start
                    else:
                        negative_carts += count
                        incorrect += int(when is not None)
            by_phase.append(hits)
        out[method] = {
            "phases": len(phases),
            "opportunities": len(starts) * len(phases),
            "hits": sum(by_phase),
            "min_hits": min(by_phase),
            "max_hits": max(by_phase),
            "delay_steps": delay,
            "positive_carts": positive_carts,
            "negative_carts": negative_carts,
            "false_positives": incorrect,
        }
    return {
        "duration": length,
        "missing": gap,
        "unrelated": noise,
        "starts": len(starts),
        "paths": out,
    }


def run():
    values = totals()
    return [
        cell(values, length, gap, noise)
        for noise in (False, True)
        for length in DURATIONS
        for gap in GAPS
    ]


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--save", action="store_true")
    args = p.parse_args()
    data = json.dumps(run(), sort_keys=True, separators=(",", ":")) + "\n"
    if args.save:
        REPORT.write_text(data, encoding="utf-8")
    elif REPORT.read_bytes() != data.encode():
        raise SystemExit("Rebuild terms-windows.json")
