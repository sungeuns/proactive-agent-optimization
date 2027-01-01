"""Deterministic sensitivity bounds for the four-second sale plan, no live traces."""

import argparse
import json
from collections import Counter
from itertools import combinations, product
from pathlib import Path

REPORT = Path(__file__).resolve().parents[2] / "results/woo-start-sensitivity.json"
GRID = range(50, 15000, 50)
WIDTH = 4000
FIXED = (2550, 8550)
ALIGNED = tuple((ko, t, t) for t in (2000, 5000, 8000, 11000) for ko in (False, True))
DRIFT = tuple((ko, 5000, t) for t in (7000, 9000) for ko in (False, True)) + (
    (True, 9000, 5000),
)
LEVELS = tuple(product((150, 400, 900), (250, 750, 1500)))
UNSEEN = tuple(
    (ko, t, t)
    for t in range(50, 11001, 50)
    if t not in {2000, 5000, 8000, 11000}
    for ko in (False, True)
)


def at(when, start, delay, linger):
    """A price at query start, then fixed delay to first pixel and half-open visibility."""
    if not start <= when < start + WIDTH:
        return "no_price"
    shown = when + delay
    if shown >= start + WIDTH:
        return "late"
    if shown + linger > start + WIDTH:
        return "lingering"
    return "strict"


def score(rows, clock, delay, linger):
    counts = Counter()
    calls = 0
    for ko, ad, start in rows:
        times = {
            "fixed": FIXED,
            "overlap": (5000, 11000),
            "plain": FIXED if ko else (ad + 550, ad + 2550),
            "hint": (ad + 550, ad + 2550),
            "signal": (start + 550,),
        }[clock]
        for t in times:
            calls += 1
            result = at(t, start, delay, linger)
            if result != "no_price":
                break
        counts[result] += 1
    return {
        "strict": counts["strict"],
        "timely": counts["strict"] + counts["lingering"],
        "lingering": counts["lingering"],
        "late": counts["late"],
        "no_price": counts["no_price"],
        "checks": calls,
    }


def sweep(rows, delay, linger):
    """Aggregate exact fixed clocks. Earliest eligible read dominates the later one."""
    masks = {}
    for t in GRID:
        outcomes = [at(t, start, delay, linger) for _, _, start in rows]
        masks[t] = tuple(
            sum(1 << i for i, v in enumerate(outcomes) if v in allowed)
            for allowed in (("strict",), ("strict", "lingering"))
        )
    pairs = Counter()
    serial = Counter()
    for a, b in combinations(GRID, 2):
        strict = masks[a][0] | masks[b][0]
        timely = masks[a][1] | masks[b][1]
        pairs[strict, timely] += 1
        if b - a >= delay:
            serial[strict.bit_count()] += 1
    hist = Counter()
    onset = Counter()
    for (good, seen), n in pairs.items():
        hist[good.bit_count()] += n
        onset[seen.bit_count()] += n
    result = {
        "strict": dict(sorted(hist.items())),
        "timely": dict(sorted(onset.items())),
        "serial_strict": dict(sorted(serial.items())),
    }
    if rows == UNSEEN:
        return {
            key: {
                "best": max(hist),
                "at_best": hist[max(hist)],
                "pairs": sum(hist.values()),
            }
            for key, hist in result.items()
        }
    if rows == ALIGNED:
        result["splits"] = []
        # Train on two distinct openings, holding both languages together.
        for i, j in combinations(range(4), 2):
            train = (3 << (2 * i)) | (3 << (2 * j))
            outcomes = Counter()
            for (good, _), n in pairs.items():
                outcomes[(good & train).bit_count(), (good & ~train).bit_count()] += n
            best = max(k[0] for k in outcomes)
            result["splits"].append(
                {
                    "train_at_ms": [rows[2 * i][2], rows[2 * j][2]],
                    "train_strict": best,
                    "test_strict_among_train_max": {
                        k: n for (v, k), n in sorted(outcomes.items()) if v == best
                    },
                }
            )
    return result


def run():
    out = {
        "scope": "hypothetical clocks only, no observed displays",
        "grid_ms": [GRID.start, GRID[-1], GRID.step],
        "window_ms": WIDTH,
        "fixed_ms": list(FIXED),
        "levels": [],
    }
    for delay, linger in LEVELS:
        level = {"delay_ms": delay, "linger_ms": linger}
        for label, rows in (("aligned", ALIGNED), ("drift", DRIFT), ("unseen", UNSEEN)):
            scenarios = {
                c: score(rows, c, delay, linger)
                for c in ("fixed", "overlap", "plain", "hint", "signal")
            }
            level[label] = {
                "n": len(rows),
                "clocks": scenarios,
                "sweep": sweep(rows, delay, linger),
            }
        out["levels"].append(level)
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    check = parser.parse_args().check
    text = json.dumps(run(), indent=2) + "\n"
    if check:
        if text != REPORT.read_text(encoding="utf8"):
            raise SystemExit("Stale sensitivity report")
    else:
        REPORT.write_text(text, encoding="utf8")
