"""Offline 2×2 registration and price-history exercise. No display or transport."""

import json
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EXT = {"html": "html", "json": "json", "run": "run.json"}
TIMES = {i: 1700000000 + i * 100 for i in (1, 2, 3, 4)}


def require(ok):
    if not ok:
        raise ValueError("Unexpected replay result")


def exact(reply, status, **fields):
    expected = dict(
        status=status, sent=False, scheduled=False, may_display=False, **fields
    )
    require(json.dumps(reply, sort_keys=True) == json.dumps(expected, sort_keys=True))


def replay(engine, path, mode, policy, case, withdrawn=False):
    late = case.startswith("late-")
    direct = case.endswith("-direct")
    first = ("waiting" if policy == "wait" else "missed") if late else "started"
    config = json.loads((ROOT / "private" / f"{mode}-{policy}.json").read_bytes())

    def visit(i):
        data = (ROOT / "public" / case / f"{i}.{EXT[mode]}").read_bytes()
        t = TIMES[i]
        if i == 1:
            return engine.handle(path, "init", t, t, data, config)
        return engine.handle(path, "sync", t, t, data)

    exact(visit(1), first)
    # One withdrawal before a price is available and one after activation.
    if withdrawn and late:
        exact(engine.handle(path, "withdraw"), "withdrawn")
        exact(visit(2), "withdrawn")
    else:
        exact(
            visit(2),
            {"waiting": "started", "missed": "missed", "started": "empty"}[first],
        )
        if withdrawn:
            exact(engine.handle(path, "withdraw"), "withdrawn")

    terminal = "withdrawn" if withdrawn else "missed" if first == "missed" else None
    candidate = terminal is None and (direct or mode == "run")
    if candidate:
        exact(
            visit(4),
            "review",
            total=99000,
            observed=TIMES[4],
            over_at=TIMES[3 if mode == "run" else 2],
        )
    else:
        exact(visit(4), terminal or "empty")
    exact(visit(4), terminal or "replay")
    return int(candidate)


def main():
    require(len(sys.argv) == 1)
    sys.path.insert(0, str(ROOT))
    import run

    reviews = {}
    withdrawn = 0
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp).resolve()
        for mode in EXT:
            counts = {}
            for policy in ("opening", "wait"):
                found = 0
                for case in (
                    "open-direct",
                    "open-hidden",
                    "late-direct",
                    "late-hidden",
                ):
                    path = folder / f"{mode}-{policy}-{case}.db"
                    found += replay(run, path, mode, policy, case)
                counts[policy] = found
            reviews[mode] = counts
            for case in ("open-direct", "late-direct"):
                path = folder / f"stop-{mode}-{case}.db"
                require(replay(run, path, mode, "wait", case, True) == 0)
                withdrawn += 1
    return {
        "cases": 4,
        "reviews": reviews,
        "duplicates": 0,
        "withdrawn": withdrawn,
        "sent": False,
    }


if __name__ == "__main__":
    try:
        print(json.dumps(main(), separators=(",", ":")))
    except (
        ImportError,
        IndexError,
        KeyError,
        OSError,
        OverflowError,
        RecursionError,
        TypeError,
        ValueError,
        sqlite3.Error,
    ):
        print("Cannot verify the offline exercise.", file=sys.stderr)
        raise SystemExit(2) from None
