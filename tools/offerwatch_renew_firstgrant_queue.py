"""Combine private offer requests from a trusted local host until a deadline or a size limit."""

import argparse
import json
import os
import select
import sqlite3
import sys
from pathlib import Path

from . import offerwatch_renew_firstgrant_offer as offers

db, core, need = offers.cli.ledger, offers.core, offers.need
ERRORS = (
    ValueError,
    TypeError,
    IndexError,
    KeyError,
    RecursionError,
    OverflowError,
    OSError,
    sqlite3.Error,
)


def line(raw):
    need(type(raw) is bytes and len(raw) <= 4096)
    r = offers.book.decode(raw)
    need(type(r) is list and len(r) == 5)
    db.label(r[0])
    core.validate(0, 0, 0, [r[1:4]])
    db.number(r[4], db.MAX_TIME)
    return r


class Queue:
    def __init__(
        self,
        path,
        send,
        policy="maximum",
        size=64,
        wait=250,
        reserve=600,
        clock=db.now,
        *,
        margin=25,
    ):
        self.path, self.send, self.clock = path, send, clock
        self.size = db.number(size, 1001)
        self.wait = db.number(wait, 60001, 0)
        self.reserve = db.number(reserve, 60001, 0)
        self.margin = db.number(margin, 60001, 0)
        need(policy in core.POLICIES)
        self.policy = policy
        info = db.transact(path, "report", {}, clock)["campaign"]
        self.until = info["until"]
        need(info["ttl"] > reserve)
        self.close = None
        self.waiters = []
        self.distinct = {}

    def release(self):
        if not self.waiters:
            return
        latest = self.clock() + self.reserve
        stale = {
            k for k, r in self.distinct.items() if min(r[-1], self.until) <= latest
        }
        packets = [r for k, r in self.distinct.items() if k not in stale]
        waiting = self.waiters
        self.close = None
        self.waiters = []
        self.distinct = {}
        try:
            states = {}
            if packets:
                result = db.transact(
                    self.path,
                    "batch",
                    {"policy": self.policy, "entries": packets},
                    self.clock,
                )
                states = {r["cart"]: r for r in result["results"]}
        except ERRORS:
            states = {}
        for pos, key in waiting:
            info = states.get(key)
            if key in stale:
                self.send({"line": pos, "action": "late"})
            elif info is None:
                self.send({"line": pos, "action": "hold"})
            elif (
                info["state"] == "held"
                and self.clock() + self.reserve >= info["expires"]
            ):
                self.send({"line": pos, "action": "late", "grant": info})
            else:
                self.send(
                    {
                        "line": pos,
                        "action": "review" if info["state"] == "held" else "skip",
                        "grant": info,
                    }
                )

    def tick(self):
        if self.close is not None and self.clock() >= self.close:
            self.release()

    def push(self, pos, raw):
        self.tick()
        try:
            row = line(raw)
            key = row[0]
            need(self.distinct.get(key, row) == row)
        except ERRORS:
            self.send({"line": pos, "action": "hold"})
            return
        t = self.clock()
        limit = min(self.until, row[-1]) - self.reserve - 1
        if t > limit:
            self.send({"line": pos, "action": "late"})
            return
        self.close = min(
            self.close if self.close is not None else t + self.wait, limit - self.margin
        )
        self.waiters.append((pos, key))
        self.distinct[key] = row
        if len(self.waiters) >= self.size or self.close <= t:
            self.release()


def serve(queue, fd):
    pending = b""
    counter = 0
    while True:
        queue.tick()
        wait = (
            None
            if queue.close is None
            else max(0, (queue.close - queue.clock()) / 1000)
        )
        if not select.select([fd], [], [], wait)[0]:
            continue
        raw = os.read(fd, 65536)
        if not raw:
            if pending:
                queue.push(counter + 1, pending)
            queue.release()
            return
        *lines, pending = (pending + raw).split(b"\n")
        for raw_line in lines:
            counter += 1
            queue.push(counter, raw_line)
        need(len(pending) <= 4096)


def main():
    if sys.argv[1:2] in (["--help"], ["-h"]):
        print("Use queue to combine one JSON request per line on stdin.")
    if sys.argv[1:2] != ["queue"]:
        return offers.main()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("queue", choices=["queue"])
    p.add_argument("--db", type=Path, required=True)
    p.add_argument("--policy", choices=core.POLICIES, default="maximum")
    p.add_argument("--size", type=int, default=64)
    p.add_argument("--wait-ms", type=int, default=250)
    p.add_argument("--reserve-ms", type=int, default=600)
    p.add_argument(
        "--margin-ms",
        type=int,
        default=25,
        help="End collection earlier to allow time for writing decisions.",
    )
    a = p.parse_args()
    try:

        def send(msg):
            print(json.dumps(msg, separators=(",", ":")), flush=True)

        serve(
            Queue(
                a.db,
                send,
                a.policy,
                a.size,
                a.wait_ms,
                a.reserve_ms,
                margin=a.margin_ms,
            ),
            sys.stdin.fileno(),
        )
    except ERRORS:
        print(
            '{"action":"hold","error":"check campaign state or local input stream"}',
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
