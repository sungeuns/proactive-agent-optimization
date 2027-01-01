"""Offline cart challenge. Replay, emit a sample, or score a JSON answer file."""

import json
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CASES = 12
WINDOWS = 2


def require(ok):
    if not ok:
        raise ValueError("Invalid data")


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def reject_number(_):
    raise ValueError("Expected an integer")


def read(path, limit=65536):
    require(path.is_file())
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    require(len(raw) <= limit)
    doc = json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=unique,
        parse_float=reject_number,
        parse_constant=reject_number,
    )
    require(type(doc) is list and len(doc) == CASES)
    return doc


def answers(doc):
    for row in doc:
        require(type(row) is list and len(row) == WINDOWS)
        for item in row:
            require(
                type(item) is dict and item.keys() == {"over_at", "status", "again"}
            )
            when = item["over_at"]
            require(when is None or (type(when) is int and 0 < when <= 9_999_999_999))
            require(type(item["again"]) is bool and type(item["status"]) is str)
    return doc


def trial(case, db, watch, gate):
    config, visits = case["config"], case["visits"]
    require(type(visits) is list and len(visits) == 4)
    results = []
    for index, visit in enumerate(visits):
        require(type(visit["packet"]) is str)
        at, raw, clocks = visit["at"], visit["packet"].encode("ascii"), visit["clocks"]
        require(type(clocks) is list and len(clocks) == (5 if index else 1))
        if index == 0:
            reply = watch.handle(db, "init", clocks[0], at, raw, config)
            require(reply == watch.view("started", through=at))
            continue
        first, ticket, replay, second, last = [
            watch.handle(db, op, now, at, raw if op == "sync" else None)
            for op, now in zip(
                ("sync", "take", "sync", "take", "sync"), clocks, strict=True
            )
        ]
        require(first["status"] == "advanced" and first["through"] == at)
        for receipt in (ticket, second):
            require(receipt["status"] in ("empty", "review"))
        for receipt in (first, ticket, replay, second, last):
            require(
                all(receipt[k] is False for k in ("sent", "scheduled", "may_display"))
            )
        require(replay == watch.view("replay", through=at, pending=False))
        require(last == watch.view("replay", through=at, pending=False))
        if index == 1:
            require(ticket["status"] == second["status"] == "empty")
            continue
        params = visit["check"]
        require(params["sku"] == config["sku"] and params["cap"] == config["cap"])
        require(params["observed"] == at)
        candidate = ticket if ticket["status"] == "review" else None
        results.append(
            {
                "over_at": ticket.get("over_at"),
                "status": gate.check(candidate, **params),
                "again": second["status"] == "review",
            }
        )
    return results


def replay():
    # Only the built-in sample imports the bundled watch and creates local DBs.
    sys.path.insert(0, str(ROOT))
    import gate
    import watch

    cases = read(ROOT / "challenge.json", 1024 * 1024)
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder).resolve()
        return [
            trial(case, base / f"{i}.db", watch, gate) for i, case in enumerate(cases)
        ]


def main(args):
    require(len(args) <= 1)
    sample = args == ["--sample"]
    actual = answers(replay() if not args or sample else read(Path(args[0])))
    if sample:
        print(json.dumps(actual, separators=(",", ":")))
        return 0
    expected = answers(read(ROOT / "expected.json"))
    failed = [
        [i + 1, j + 1]
        for i in range(CASES)
        for j in range(WINDOWS)
        if actual[i][j] != expected[i][j]
    ]
    total = CASES * WINDOWS
    print(
        json.dumps(
            {
                "passed": total - len(failed),
                "total": total,
                "failed": failed,
                "sent": False,
            }
        )
    )
    return int(bool(failed))


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        OverflowError,
        RecursionError,
        ImportError,
        sqlite3.Error,
    ):
        print("Cannot read or validate the offline trial or answers.", file=sys.stderr)
        sys.exit(2)
