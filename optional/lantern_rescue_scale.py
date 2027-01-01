"""Exhaustive timing sensitivity for a single movable recheck. No network or clocks."""

import argparse
import json
from collections import Counter
from dataclasses import dataclass
from fractions import Fraction
from itertools import accumulate
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "results/lantern-rescue-scale.json"
CENTER = 144
LENGTH = 2 * CENTER
WIDTHS = (1, 3, 12, 48)
LOSS = ("independent", "shared", "early_hint", "all")
UNIT = 100


@dataclass(frozen=True)
class Case:
    start: int | None
    hint: int | None
    weight: int


def population(peak, drift):
    """Joint synthetic distribution. Only hint is seen before any live update."""
    for t in range(1, LENGTH + 1):
        w = 1 + LENGTH * int(peak and t == CENTER)
        yield Case(t, t, 6 * w)
        yield Case(t, t - drift, w)
        yield Case(t, t + drift, w)
        yield Case(t, None, 2 * w)
        yield Case(None, t, w)
        yield Case(None, None, w)


def timer(hint, center=CENTER, error=1):
    """Protect any fixed hit under bounded error, without requiring a duration."""
    if type(error) is not int or error < 0:
        raise ValueError("Bad error bound")
    if hint is None:
        return center
    if center < hint - error:
        return hint
    return min(center, hint + error)


def bounds(n, gain, loss, missed):
    """Sharp net change under unknown coupling between misses and timer effects."""
    if (
        any(type(v) is not int or v < 0 for v in (n, gain, loss, missed))
        or gain + loss > n
        or missed > n
    ):
        raise ValueError("Inconsistent counts")
    return (
        max(0, missed - n + gain) - min(missed, loss),
        min(missed, gain) - max(0, missed - n + loss),
    )


def cutoff(n, fixed, hinted, factor):
    """Largest independent live success rate for a coverage factor, or None."""
    if not (0 < fixed <= n and 0 <= hinted <= n and factor > 1):
        raise ValueError("Invalid coverage or factor")
    excess = hinted - factor * fixed
    if excess < 0:
        return None
    return Fraction(excess, n * (factor - 1) + excess)


def optima(weights, width):
    """Best one and two fixed probes. Search over every pair without using a hint."""
    prefix = [0, *accumulate(weights)]
    n = len(weights)
    # All openings are in 1..n. Moving a later probe to n never reduces coverage.
    one = [prefix[t] - prefix[max(0, t - width)] for t in range(n + 1)]
    two = max(
        one[t] + prefix[u] - prefix[max(t, u - width)]
        for t in range(1, n + 1)
        for u in range(t + 1, n + 1)
    )
    high = max(one)
    return high, two, max(t for t, hits in enumerate(one) if hits == high)


def misses(case, mode):
    """Missed fraction in hundredths, conditional on a given opening."""
    if mode == "independent":
        return 1
    if mode == "shared":
        return 10
    if mode == "early_hint":
        return UNIT * int(case.hint is not None and case.hint < case.start)
    if mode == "all":
        return UNIT
    raise ValueError("Unknown failure mechanism")


def covers(start, width, probe):
    return start is not None and start <= probe < start + width


def study(peak, drift, width):
    # The chosen schedules are frozen before scoring the joint distribution.
    center, second = CENTER, CENTER + width
    # Secondary cost control. Pick the last equally good fixed time. A later
    # timer cannot add early reads when live checks always run at the opening.
    latest = center + width - 1 if peak else LENGTH
    totals = Counter()
    weights = Counter()
    failures = {mode: Counter() for mode in LOSS}
    pairs = {mode: {k: Counter() for k in ("hint", "guard")} for mode in LOSS}
    scores = {
        mode: {"fixed": Counter(), "hint": Counter(), "guard": Counter()}
        for mode in LOSS
    }
    for case in population(peak, drift):
        t, h, w = case.start, case.hint, case.weight
        timers = {
            "fixed": center,
            "hint": h if h is not None else center,
            "guard": timer(h),
        }
        totals["registered"] += w
        if t is None:
            totals["canceled"] += w
            continue
        weights[t] += w
        totals["eligible"] += w
        hit = {k: covers(t, width, x) for k, x in timers.items()}
        totals["poll2"] += w * int(hit["fixed"] or covers(t, width, second))
        for k, yes in hit.items():
            totals[k] += w * yes
            totals[k + "_only"] += w * (yes and not hit["fixed"])
            totals[k + "_lost"] += w * (hit["fixed"] and not yes)
        for mode in LOSS:
            lost = w * misses(case, mode)
            timely = w * UNIT - lost
            failures[mode][t] += lost
            for k, x in timers.items():
                # On timely delivery, a timer strictly before the start is extra.
                # A timer at or after the live check is merged or canceled.
                scores[mode][k]["extra"] += timely * (x < t)
                scores[mode][k]["rescued"] += lost * hit[k]
                if k != "fixed":
                    pairs[mode][k]["gain"] += lost * (hit[k] and not hit["fixed"])
                    pairs[mode][k]["loss"] += lost * (hit["fixed"] and not hit[k])

    n, r = totals["eligible"], totals["registered"]
    profile = [weights[t] for t in range(1, LENGTH + 1)]
    if optima(profile, width) != (totals["fixed"], totals["poll2"], latest):
        raise ValueError("Nonoptimal fixed schedule")

    def work(hits, opens, signals=0):
        # Save per-population expectations, exact in hundredths of one operation.
        # 'opens' is the number of checks after registration before cart validation.
        return {
            "hits": hits / UNIT,
            "checks": opens / UNIT,
            "http": r + (opens + 3 * hits) / UNIT,
            "sends": signals,
        }

    waits = {k: work(totals[k] * UNIT, r * UNIT) for k in ("fixed", "hint", "guard")}
    waits["poll2"] = work(totals["poll2"] * UNIT, (2 * r - totals["fixed"]) * UNIT)
    live = {}
    for mode in LOSS:
        lost = failures[mode]
        f = sum(lost.values())
        forward = n * UNIT - f
        if any(lost[t] * n != weights[t] * f for t in weights):
            raise ValueError("Failure mass shifted the optimal fixed schedule")
        entry = {
            "missed": f / UNIT,
            "alone": work(forward, forward, 2 * n),
            "if_retry_only_on_failure": n * (200 if mode == "all" else 110) / UNIT,
        }
        extra = sum(weights[t] * UNIT - lost[t] for t in weights if t > latest)
        entry["latest"] = work(
            forward + scores[mode]["fixed"]["rescued"], r * UNIT + extra, 2 * n
        )
        live[mode] = entry
        for k, row in scores[mode].items():
            result = work(forward + row["rescued"], r * UNIT + row["extra"], 2 * n)
            if k != "fixed":
                pair = pairs[mode][k]
                lo, hi = bounds(
                    n * UNIT, totals[k + "_only"] * UNIT, totals[k + "_lost"] * UNIT, f
                )
                delta = pair["gain"] - pair["loss"]
                if (
                    not lo <= delta <= hi
                    or delta != row["rescued"] - scores[mode]["fixed"]["rescued"]
                ):
                    raise ValueError("Inconsistent paired counts")
                if (
                    drift <= 1
                    and k == "guard"
                    and (pair["loss"] or row["extra"] > scores[mode]["fixed"]["extra"])
                ):
                    raise ValueError("Protection failed")
                result.update(
                    gain=pair["gain"] / UNIT,
                    loss=pair["loss"] / UNIT,
                    limits=[lo / UNIT, hi / UNIT],
                )
            entry[k] = result

    def threshold(k, factor):
        value = cutoff(n, totals["fixed"], totals[k], factor)
        return None if value is None else str(value)

    return {
        "peak": peak,
        "drift": drift,
        "width": width,
        "latest": latest,
        "eligible": n,
        "canceled": totals["canceled"],
        "poll": waits,
        "live": live,
        "max_live_rate": {
            k: {str(factor): threshold(k, factor) for factor in (10, 100)}
            for k in ("hint", "guard")
        },
    }


def report():
    return {
        "kind": "synthetic timing opportunities, no observed delivery",
        "slot_minutes": 5,
        "center": CENTER,
        "start_slots": LENGTH,
        "rows": [
            study(peak, drift, width)
            for peak in (False, True)
            for drift in (1, 2)
            for width in WIDTHS
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    result = report()
    data = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.write:
        OUT.write_text(data, encoding="utf8")
    if OUT.read_text(encoding="utf8") != data:
        raise ValueError("Saved sensitivity results changed")
    print("Timing profiles verified:", len(result["rows"]), "x", len(LOSS))


if __name__ == "__main__":
    main()
