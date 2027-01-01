"""Replay recorded carts with four private watches on one offline device."""

import json
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def require(condition):
    if not condition:
        raise ValueError("Unexpected replay result")


def records(name):
    with (ROOT / name).open("rb") as f:
        raw = f.read(1024 * 1024 + 1)
    require(len(raw) <= 1024 * 1024)
    doc = json.loads(raw.decode("utf-8"))
    require(type(doc) is list and len(doc) == 12)
    return doc


def trial(db, number, case, expected, batch, watch, gate):
    config, visits = case["config"], case["visits"]
    require(config["sku"] == "SKU0000" and config["cap"] == 100000)
    require(len(visits) == 4 and len(expected) == 2)
    users = {
        "primary": config,
        "peer": config | {"sku": "SKU0001"},
        "wide": config | {"cap": 124000},
        "off": config,
    }
    ready = peer = decisions = 0
    for i, visit in enumerate(visits):
        at, raw = visit["at"], visit["packet"].encode("ascii")
        clocks = visit["clocks"]
        if i == 0:
            require(len(clocks) == 1)
            started = batch.handle(db, "init", clocks[0], at, raw, users=users)
            require(started == dict.fromkeys(users, watch.view("started", through=at)))
            stopped = batch.handle(db, "withdraw", keys=["off"])
            require(stopped == {"off": watch.view("withdrawn")})
            continue
        first, tickets, repeated, second, last = [
            batch.handle(db, op, now, at, raw if op == "sync" else None)
            for op, now in zip(
                ("sync", "take", "sync", "take", "sync"), clocks, strict=True
            )
        ]
        for reply in (first, tickets, repeated, second, last):
            require(reply.keys() == users.keys())
            require(reply["off"] == watch.view("withdrawn"))

        # Only the fifth path had a rise on the second product between visits.
        # That check has no recorded guest quote and never consumes the first SKU's cart.
        over = expected[i - 2]["over_at"] if i >= 2 else None
        other = json.loads(raw)[2][-2] if number == 5 and i == 3 else None
        for tag, high in (("primary", over), ("peer", other), ("wide", None)):
            require(
                first[tag]
                == watch.view("advanced", through=at, pending=high is not None)
            )
            receipt = (
                watch.view("review", observed=at, over_at=high, total=99000)
                if high is not None
                else watch.view("empty")
            )
            require(tickets[tag] == receipt)
            require(second[tag] == watch.view("empty"))
            require(
                repeated[tag]
                == last[tag]
                == watch.view("replay", through=at, pending=False)
            )
        peer += tickets["peer"]["status"] == "review"
        if i >= 2:
            params = visit["check"]
            require(params["sku"] == config["sku"] and params["cap"] == config["cap"])
            require(params["observed"] == at)
            ticket = tickets["primary"]
            status = gate.check(
                ticket if ticket["status"] == "review" else None, **params
            )
            answer = {
                "over_at": ticket.get("over_at"),
                "status": status,
                "again": second["primary"]["status"] == "review",
            }
            require(watch.encode(answer) == watch.encode(expected[i - 2]))
            ready += status == "ready"
            decisions += 1
    return decisions, ready, peer


def main():
    require(len(sys.argv) == 1)
    sys.path.insert(0, str(ROOT))
    import batch
    import gate
    import watch

    cases = records("challenge.json")
    answers = records("expected.json")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp).resolve()
        totals = [
            trial(folder / f"{i}.db", i, case, expected, batch, watch, gate)
            for i, (case, expected) in enumerate(zip(cases, answers, strict=True), 1)
        ]
    decisions, ready, peer = map(sum, zip(*totals, strict=True))
    require((decisions, ready, peer) == (24, 15, 1))
    return {
        "cases": len(cases),
        "decisions": decisions,
        "ready": ready,
        "peer": peer,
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
        print("Cannot verify the offline replay.", file=sys.stderr)
        raise SystemExit(2) from None
