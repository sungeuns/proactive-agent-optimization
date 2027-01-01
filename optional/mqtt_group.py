"""Public notice fan-out using one or many connections to a private broker."""

import argparse
import json
import time
from contextlib import ExitStack

from tools.mqtt_watch import Board, check, decode, encode, notice

from .mqtt_panel import ROOT

RESULT = ROOT / "results/mqtt-group.json"
SIZES = (1, 8, 32, 128)
MODES = ("individual", "shared", "local")
END = 2080000000
AT = END - 600


def audience(size):
    return [
        {"active": i % 4 != 3, "ceiling": 90000 if i % 4 == 2 else 100000}
        for i in range(size)
    ]


def route(size, mode, received):
    """Replay each observed delivery. No per-person thresholds go to the broker."""
    grants = audience(size)
    check(mode in MODES and len(received) == (1 if mode == "local" else size))
    candidates = set()
    delivered = set()
    for index, events in enumerate(received):
        board = Board(["LAMP"])
        ids = range(size) if mode == "local" else [index]
        for rev in events:
            check(rev == 2)
            body = encode(notice(rev, 95000, END))
            if board.accept("LAMP", body):
                delivered.update(ids)
                for identity in ids:
                    grant = grants[identity]
                    if grant["active"] and board.candidate(
                        "LAMP", grant["ceiling"], AT
                    ):
                        candidates.add(identity)
    return {"seen": len(delivered), "shortlist": sorted(candidates)}


def observe(size, mode, early):
    from .mqtt_lab import ITEM, Link, broker

    topic = "$share/work/" + ITEM if mode == "shared" else ITEM
    count = 1 if mode == "local" else size
    offer = notice(2, 95000, END)

    def publish():
        return sender.send(ITEM, encode(offer), True)

    with broker() as site, Link(site, "sell0000", seller=True) as sender:
        if early:
            ack = publish()
        with ExitStack() as stack:
            links = [
                stack.enter_context(Link(site, f"user{i:04d}", topic))
                for i in range(count)
            ]
            if not early:
                ack = publish()
            time.sleep(0.8)
        seen = []
        wire = []
        retained = 0
        for link in links:
            history = []
            for _when, name, body, ret, qos in link.messages:
                check(qos == 1 and name == ITEM and decode(body) == offer)
                retained += ret
                history.append(2)
            seen.append(history)
            wire.append(link.stats()[3:5])
    return {
        "size": size,
        "mode": mode,
        "early": early,
        "ack": ack,
        "messages": seen,
        "wire": wire,
        "seller": sender.stats()[3:5],
        "retained": retained,
        **route(size, mode, seen),
    }


def audit(row):
    size, mode, early = row["size"], row["mode"], row["early"]
    check(size in SIZES and mode in MODES and type(early) is bool)
    check(row["ack"] in (0, 16))
    a = row["messages"]
    check(len(a) == len(row["wire"]))
    for stats in row["wire"] + [row["seller"]]:
        check(len(stats) == 2 and all(type(v) is int and v > 0 for v in stats))
    check(sum(map(len, a)) * int(early) == row["retained"])
    replay = route(size, mode, a)
    check(all(row[k] == v for k, v in replay.items()))
    truth = {i for i in range(size) if i % 4 < 2}
    check(set(replay["shortlist"]) <= truth)
    rx = sum(sum(w) for w in row["wire"])
    return {
        "size": size,
        "mode": mode,
        "early": early,
        "expected": len(truth),
        "received": sum(map(len, a)),
        "seen": row["seen"],
        "matched": len(row["shortlist"]),
        "clients": rx,
        "seller": sum(row["seller"]),
        "bytes": rx + sum(row["seller"]),
    }


def rows():
    data = json.loads(RESULT.read_bytes())
    check(
        [(r["size"], r["mode"], r["early"]) for r in data]
        == [
            (size, mode, early)
            for early in (True, False)
            for size in SIZES
            for mode in MODES
        ]
    )
    return [audit(r) for r in data]


def measure():
    check(not RESULT.exists())
    data = []
    for early in (True, False):
        for size in SIZES:
            for mode in MODES:
                row = observe(size, mode, early)
                print(audit(row), flush=True)
                data.append(row)
    with RESULT.open("x") as out:
        out.write(json.dumps(data, separators=(",", ":"), sort_keys=True) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    if parser.parse_args().measure:
        measure()
    else:
        for r in rows():
            print(r)
