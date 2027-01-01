"""Replay only wake decisions. The host, not an advertised time, validates offers."""

import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools import lantern_rescue as gate


def inputs():
    if (ROOT / "observations.json").is_file():
        return json.loads((ROOT / "observations.json").read_bytes())
    from optional.lantern_rescue_kit import observations

    return observations()


def replay(path, stream, validate):
    wakes = []
    display = None
    with TemporaryDirectory() as folder:
        file = Path(folder) / "watch.db"
        with closing(sqlite3.connect(file)) as db:
            gate.enroll(db, path, **stream["timer"])
        for step, tick in enumerate(stream["ticks"], 1):
            with closing(sqlite3.connect(file)) as db:
                if gate.claim(db, path, **tick):
                    wakes.append(step)
                    if validate(step):
                        display = step
                        gate.stop(db)
                if gate.claim(db, path, **tick):
                    raise RuntimeError("Duplicate check")
    return [wakes, display]


if __name__ == "__main__":
    data = inputs()
    if len(data) != 14:
        raise ValueError("Incomplete campaign set")
    for key, item in data.items():
        print(key, end="  ")
        for path in gate.PATHS:
            outcome = replay(
                path, item["agent"], lambda step, store=item["store"]: store[step - 1]
            )
            if outcome != item["reference"][path]:
                raise ValueError("Different wake or eligibility")
            print(path, outcome[0], end="  ")
        print()
    print("70개 확인 경로가 HTML·JSON 실측과 일치합니다.")
