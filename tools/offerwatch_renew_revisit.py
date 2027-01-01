"""Local two-arm D7 audit from opt-in records. Only the example contains events."""

import argparse
import json
import sys
from collections import Counter

D7, END = 7 * 86400, 8 * 86400
SCREENS = ("shown", "miss", "invalid", "unknown")
MANUAL = {"manual_check", "manual_watch"}
ACTIONS = MANUAL | {"refresh", "prompted", "dismiss"}
MAX_BYTES = 4 * 1024 * 1024


def require(ok):
    if not ok:
        raise ValueError("Invalid D7 study")


def fields(x, keys):
    require(type(x) is dict and x.keys() == set(keys.split()))


def count(n, maximum):
    require(type(n) is int and 0 <= n <= maximum)


def classify(row):
    """A positive survives right censoring. An incomplete negative stays open."""
    fields(row, "optIn screen observedSeconds events")
    require(row["optIn"] is True and row["screen"] in SCREENS)
    end, events = row["observedSeconds"], row["events"]
    count(end, END)
    require(type(events) is list and len(events) <= 4096)
    kinds = set()
    last = -1
    for item in events:
        require(type(item) is list and len(item) == 2)
        age, kind = item
        count(age, end - 1)
        require(age >= last and type(kind) is str and kind in ACTIONS)
        last = age
        if age >= D7:
            kinds.add(kind)
    manual = bool(kinds & MANUAL)
    return Counter(
        observed=1,
        manual=int(manual),
        confirmedNo=int(not manual and end == END),
        censored=int(not manual and end < END),
        refresh=int("refresh" in kinds),
        prompted=int("prompted" in kinds),
        anyAction=int(bool(kinds)),
    )


def bounds(n, low, high):
    require(0 <= low <= high <= n)
    return {"n": n, "low": low, "high": high}


def summarize(c, absent=0):
    n = c["observed"] + absent
    return {
        "reuse": bounds(n, c["manual"], n - c["confirmedNo"]),
        "confirmedNo": c["confirmedNo"],
        "censored": c["censored"],
        "refresh": c["refresh"],
        "prompted": c["prompted"],
        "anyAction": c["anyAction"],
    }


def arm(group):
    fields(group, "assigned withdrawn rows")
    n, withdrawn, rows = group["assigned"], group["withdrawn"], group["rows"]
    count(n, 10**8)
    count(withdrawn, n)
    require(type(rows) is list and len(rows) + withdrawn <= n)
    by_screen = {key: Counter() for key in SCREENS}
    total = Counter()
    for row in rows:
        c = classify(row)
        by_screen[row["screen"]].update(c)
        total.update(c)
    absent = n - len(rows)
    # Unknown display can still have confirmed reuse, or a confirmed negative.
    possible = sum(
        by_screen[k]["observed"] - by_screen[k]["confirmedNo"]
        for k in ("shown", "unknown")
    )
    return {
        **summarize(total, absent),
        "withdrawn": withdrawn,
        "missing": absent - withdrawn,
        "shownAndReuse": bounds(n, by_screen["shown"]["manual"], possible + absent),
        "byScreen": {k: summarize(c) for k, c in by_screen.items()},
    }


def difference(a, b):
    """Exact bounds on B minus A. Zero denominator means no comparison."""
    n = a["n"] * b["n"]
    if not n:
        return None
    return {
        "denominator": n,
        "low": b["low"] * a["n"] - a["high"] * b["n"],
        "high": b["high"] * a["n"] - a["low"] * b["n"],
    }


def audit(data):
    fields(data, "source A B")
    require(data["source"] in ("synthetic", "local"))
    a, b = arm(data["A"]), arm(data["B"])
    return {
        "source": data["source"],
        "A": a,
        "B": b,
        "BminusA": {
            key: difference(a[key], b[key]) for key in ("reuse", "shownAndReuse")
        },
    }


def example():
    def row(screen, *actions, end=END):
        return {
            "optIn": True,
            "screen": screen,
            "observedSeconds": end,
            "events": [[D7 + i, a] for i, a in enumerate(actions)],
        }

    return {
        "source": "synthetic",
        "A": {
            "assigned": 8,
            "withdrawn": 1,
            "rows": [
                row("shown", "manual_check", "manual_watch"),
                row("shown", "refresh"),
                row("miss", "prompted"),
                row("miss", "refresh", end=D7 + 1),
                row("unknown", "manual_check"),
                row("invalid", "dismiss"),
            ],
        },
        "B": {
            "assigned": 8,
            "withdrawn": 0,
            "rows": [
                row("shown", "manual_check"),
                row("shown", "manual_watch"),
                row("shown", "manual_check", end=D7 + 1),
                row("shown", "refresh"),
                row("miss", "manual_watch"),
                row("miss"),
                row("unknown", end=D7),
                row("invalid", "refresh"),
            ],
        },
    }


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs))
    return obj


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--example", action="store_true", help="Print synthetic input")
    mode.add_argument("--stdin", action="store_true", help="Audit one local JSON study")
    args = parser.parse_args()
    try:
        data = example()
        if args.stdin:
            raw = sys.stdin.buffer.read(MAX_BYTES + 1)
            require(len(raw) <= MAX_BYTES)
            data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
        print(json.dumps(data if args.example else audit(data), indent=2))
    except (OSError, ValueError, RecursionError):
        parser.error("Invalid local study. Check consent, fields, counts and times.")


if __name__ == "__main__":
    main()
