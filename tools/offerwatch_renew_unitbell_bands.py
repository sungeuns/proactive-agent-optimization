"""Score the disclosed quantity thresholds on an offline merchant trace."""

import csv
import json
import runpy
import sys
from bisect import bisect_right
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_unitbell_compare as trace
else:
    path = Path(__file__)
    sibling = (
        "compare.py"
        if path.name == "bands.py"
        else "offerwatch_renew_unitbell_compare.py"
    )
    trace = SimpleNamespace(**runpy.run_path(str(path.with_name(sibling))))

LEVELS = {
    "positive": (1,),
    "local": (1, 3),
    "pair": (1, 2),
    "powers": (1, 2, 4, 8, 16, 32, 64),
    "exact": (),
}


def disclose(count, cuts):
    """Return lower and inclusive upper bounds. None denotes no usable evidence."""
    if count is None:
        return None
    if not cuts:
        return count, count
    i = bisect_right(cuts, count)
    return (cuts[i - 1] if i else 0, cuts[i] - 1 if i < len(cuts) else 999999)


def analyze(rows, qty, cap):
    trace.need(
        type(qty) is int
        and 1 <= qty <= 99
        and type(cap) is int
        and 1 <= cap <= trace.MAX_PRICE
    )

    def read(cuts):
        prior = last = None
        changes = ambiguous = 0
        starts = set()
        for t, p, shipping, count in rows[:-1]:
            band = disclose(count, cuts)
            key = (p, shipping, band)
            changes += key != last
            last = key
            if band is None:
                now = None
            elif band[0] < qty <= band[1]:
                ambiguous += 1
                now = None
            else:
                now = band[0] >= qty and qty * p + shipping <= cap
            if prior is False and now:
                starts.add(t)
            prior = now
        return changes, ambiguous, starts

    baseline = read(())[2]
    policies = {}
    for name, cuts in LEVELS.items():
        changes, ambiguous, starts = read(cuts)
        trace.need(starts <= baseline)
        policies[name] = {
            "thresholds": list(cuts),
            "updates": changes,
            "ambiguous": ambiguous,
            "caught": len(starts),
            "missed": len(baseline - starts),
        }
    return {
        "qty": qty,
        "cap": cap,
        "observations": len(rows) - 1,
        "opportunities": len(baseline),
        "bands": policies,
    }


if __name__ == "__main__":
    try:
        path, quantity, budget = sys.argv[1:]
        with Path(path).open("rb") as f:
            rows = trace.parse(f.read(trace.LIMIT + 1))
        print(
            json.dumps(
                analyze(
                    rows,
                    trace.number(quantity, 1, 99),
                    trace.number(budget, 1, trace.MAX_PRICE),
                ),
                separators=(",", ":"),
            )
        )
    except (ValueError, OSError, csv.Error):
        sys.exit("Check quantity trace and band settings.")
