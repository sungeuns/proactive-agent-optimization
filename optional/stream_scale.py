"""Count actual per-watch work for one public inbox, with a synthetic Store API."""

import argparse
import functools
import json
import tempfile
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from tests.test_unsignalled_live import Guest, quote
from tools import ack, bell, stream
from tools import store_clock as c
from tools.sale_times import require

OUT = Path(__file__).resolve().parents[1] / "results/stream-scale.json"
START = 1900000000000
FEES = (2200, 3300, 0, 2200, 0, 2200)
SIZES = ((10, 1), (100, 1), (100, 10), (100, 100), (1000, 1), (1000, 100), (1000, 1000))
MODES = ("native", "broadcast", "routed")
PUBLIC = {"origin": c.LAB, "product": [11, "LEAD-B"]}


class Simulated(Guest):
    def __init__(self, fee):
        super().__init__()
        self.fee = fee

    def __call__(self, path, token=None, payload=None, *, html=False):
        response = super().__call__(path, token, payload, html=html)
        return (
            (c.compact(quote(fee=self.fee)), None)
            if path.endswith("add-item")
            else response
        )


def run(seats, eligible, method):
    tick = START

    def clock():
        return tick

    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.object(bell, "now", clock),
        patch.object(c, "millis", clock),
        patch.object(ack, "handoff", functools.partial(ack.handoff, clock=clock)),
    ):
        base = Path(tmp).resolve()
        host = base / "host"
        sender = base / "sender"
        config = PUBLIC | {"until": START // 1000 + 300}
        stream.start(host, config)
        ack.handoff(
            sender, "start", config | {"attempts": 3, "interval": 2}, role="sender"
        )
        for j in range(seats):
            p = {
                "origin": c.LAB,
                "item": [11, "LEAD-B", 100000 if j < eligible else 99999],
                "until": config["until"],
                "interval": 2,
                "budget": 4,
            }
            stream.join(host, "a" + str(j), p, twice=True)
        log = []
        guests = []

        def factory(origin):
            require(origin == c.LAB)
            guest = Simulated(FEES[len(log)])
            guests.append(guest)
            return guest

        for i, fee in enumerate(FEES):
            tick += 10000
            sent = 0
            if i:
                msg = PUBLIC | {"ready": tick, "expires": tick + 75000}
                if method != "native":
                    msg["total"] = 100000 + fee
                ack.handoff(sender, "queue", msg)
                packet = ack.handoff(sender, "next")
                reply = stream.store(host, packet)
                ack.handoff(sender, "ack", reply)
                sent = len(c.compact(packet)) + len(c.compact(reply)) + 2
            rows = []
            stream.dispatch(
                host,
                visit=i == 0,
                broadcast=method == "broadcast",
                factory=factory,
                lab=True,
                emit=rows.append,
            )
            require(
                len(rows) == seats
                and {r["member"] for r in rows} == {"a" + str(j) for j in range(seats)}
            )
            for row in rows:
                approved = int(row["member"][1:]) < eligible
                expect = approved and (i == 2 or (i == 4 and method != "native"))
                require(len(row["alerts"]) == int(expect))
                if expect:
                    alert = row["alerts"][0]
                    require(alert["total"] == 100000 and alert["number"] == i // 2)
            require(all(len(g.calls) == 3 for g in guests))
            log.append(
                {
                    "states": dict(Counter(r["state"] for r in rows)),
                    "calls": sum("at" in r for r in rows),
                    "carts": len(guests),
                    "requests": sum(len(g.calls) for g in guests),
                    "alerts": sum(len(r["alerts"]) for r in rows),
                    "body": sent,
                }
            )
            guests.clear()
        return log


def summarize(steps):
    return {
        "members": steps[0]["calls"],
        "decisions": sum(sum(r["states"].values()) for r in steps[1:]),
        "calls": sum(r["calls"] for r in steps[1:]),
        **{
            k: sum(r[k] for r in steps) for k in ("alerts", "carts", "requests", "body")
        },
    }


def check(rows, n, m, mode):
    require(len(rows) == 6)
    native = mode == "native"
    broadcast = mode == "broadcast"
    for i, r in enumerate(rows):
        counts = Counter()
        if i == 0 or (native and i < 4):
            counts["checked"] = n
        elif native:
            counts["done"] = n
        else:
            if i in (2, 3, 4):
                counts["checked"] = m
            if i == 5:
                counts["done"] = m
            counts["skip" if broadcast else "same"] += n - sum(counts.values())
        require(Counter(r["states"]) == counts and sum(r["states"].values()) == n)
        require(r["calls"] == (n if broadcast else counts["checked"]))
        require(r["carts"] == counts["checked"] and r["requests"] == 3 * r["carts"])
        require(r["alerts"] == (m if i == 2 or (not native and i == 4) else 0))
        require(r["body"] == (0 if not i else 207 if native else 222))
    return summarize(rows)


def verify(data):
    require(len(data) == len(SIZES))
    out = []
    for row, (n, m) in zip(data, SIZES, strict=True):
        require(
            (row["members"], row["eligible"]) == (n, m)
            and set(row["arms"]) == set(MODES)
        )
        out.append(
            {
                "members": n,
                "eligible": m,
                "arms": {k: check(row["arms"][k], n, m, k) for k in MODES},
            }
        )
    return out


def measure():
    out = []
    for n, m in SIZES:
        arms = {}
        for k in MODES:
            steps = run(n, m, k)
            print(n, m, k, check(steps, n, m, k), flush=True)
            arms[k] = steps
        out.append({"members": n, "eligible": m, "arms": arms})
    return out


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    args = cli.parse_args()
    data = measure() if args.measure else json.loads(OUT.read_bytes())
    summary = verify(data)
    if args.measure:
        OUT.write_bytes(c.compact(data) + b"\n")
    else:
        print(summary[-1])
