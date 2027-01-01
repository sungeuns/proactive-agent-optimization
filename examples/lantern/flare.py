"""Replay only agent wake decisions using the local exercise. No customer or network I/O."""

import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools import lantern_flare as gate


def inputs():
    if (ROOT / "events.json").is_file() and (ROOT / "expected.json").is_file():
        return [
            json.loads((ROOT / f).read_bytes())
            for f in ("events.json", "store.json", "expected.json")
        ]
    from optional import lantern_flare as study
    from optional.lantern_flare_kit import shop_state

    _, rows = study.compare()
    events = {
        r["kind"]: [s["tick"] for s in r["rounds"]] for r in study.repeat()["rows"]
    }
    outcomes = {
        case: {
            path: {
                "checks": row["json_" + path]["wake"],
                "display": row["json_" + path]["display"],
            }
            for path in gate.PATHS
        }
        for case, row in rows.items()
    }
    return events, shop_state(study.repeat()), outcomes


def simulate(path, events, lookup):
    display = None
    checks = []
    with TemporaryDirectory() as folder:
        for event in events:
            tick = gate.Tick(**event)
            with closing(sqlite3.connect(Path(folder) / "watch.db")) as db:
                if gate.claim(db, path, tick):
                    checks.append(tick.step)
                    # Simulate feedback from the independent cart and display verifier.
                    if lookup(tick.step) == 0:
                        display = tick.step
                        gate.stop(db)
                if gate.claim(db, path, tick):
                    raise RuntimeError("Duplicate wake")
    return {"checks": checks, "display": display}


if __name__ == "__main__":
    signals, store, expected = inputs()
    if len(signals) != 10 or set(signals) != set(expected):
        raise ValueError("Incomplete study")
    for name, events in signals.items():
        print(name, end="  ")
        for path in gate.PATHS:
            calls = simulate(
                path, events, lambda step, caps=store[name]: caps[step - 1]
            )
            if calls != expected[name][path]:
                raise RuntimeError("Unexpected check sequence")
            print(path, calls["checks"], end="  ")
        print()
    print("50개 경로의 재확인 시점 일치")
