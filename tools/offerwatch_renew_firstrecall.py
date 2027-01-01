"""Read a private FirstGrant ledger. A caller must bind each slot to its own recipient."""

import argparse
import json
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

from . import offerwatch_renew_firstgrant_queue as previous

db, need, core = previous.db, previous.need, previous.core
STATES = {
    "taken": "지원 확인",
    "revoked": "지원 회수",
    "withdrawn": "신청 철회",
    "used": "사용 완료",
    "expired": "기간 종료",
    "unknown": "다시 확인",
}
ERRORS = previous.ERRORS
FIELDS = ("cart", "a", "b", "amount", "cutoff", "expires", "taken")


def bind(slot, receipt):
    db.label(slot)
    need(type(receipt) is dict and type(receipt.get("grant")) is dict)
    g = receipt["grant"]
    need(set(g) == set(FIELDS) | {"state"} and g["state"] == "taken")
    db.label(g["cart"])
    need(slot != g["cart"])
    core.validate(0, 0, 0, [[g["a"], g["b"], g["amount"]]])
    for name in ("taken", "expires", "cutoff"):
        db.number(g[name], db.MAX_TIME)
    need(g["taken"] < g["expires"] <= g["cutoff"])
    return tuple(g[n] for n in FIELDS)


def encode(packet, html=False):
    slot, taken, expires, stamp, state = packet
    db.label(slot)
    for t in (taken, expires, stamp):
        db.number(t, db.MAX_TIME)
    need(taken < expires and state in STATES)
    if html:
        return f'<output data-ticket="{slot}" data-start="{taken}" data-end="{expires}" data-at="{stamp}" data-state="{state}">{STATES[state]}</output>'
    return json.dumps(packet, separators=(",", ":"))


def identity(path):
    info = path.stat()
    need(path.is_file() and not path.is_symlink() and info.st_nlink == 1)
    return info.st_dev, info.st_ino


class Reader:
    """One stable, read-only connection for all previously verified receipts of one campaign."""

    def __init__(self, path, receipts, clock=db.now):
        self.path, self.clock = path, clock
        self.identity = identity(path)
        need(type(receipts) is dict and 0 < len(receipts) <= 10000)
        self.slots = {k: bind(k, r) for k, r in receipts.items()}
        names = {v[0] for v in self.slots.values()}
        need(len(names) == len(receipts) and names.isdisjoint(self.slots))
        self.chunks = []
        names = sorted(names)
        for start in range(0, len(names), 400):
            chunk = names[start : start + 400]
            self.chunks.append(
                (
                    "SELECT cart,a,b,amount,cutoff,expires,taken,state FROM grants WHERE cart IN ("
                    + ",".join("?" for _ in chunk)
                    + ")",
                    chunk,
                )
            )
        self.last = 0
        self.version = None
        self.rows = {}
        self.ended = {}
        self.probes = 0
        self.queries = 0
        self.connection = sqlite3.connect(
            path.absolute().as_uri() + "?mode=ro", uri=True, timeout=0.1
        )

    def close(self):
        self.connection.close()

    def read(self, force=False):
        need(identity(self.path) == self.identity)
        stamp = db.number(self.clock(), db.MAX_TIME)
        need(stamp >= self.last)
        c = self.connection
        self.probes += 1
        version = c.execute("PRAGMA data_version").fetchone()[0]
        if force or version != self.version:
            with c:
                c.execute("BEGIN")
                ts = c.execute("SELECT stamp FROM campaign").fetchall()
                need(len(ts) == 1)
                rows = {}
                for sql, keys in self.chunks:
                    self.queries += 1
                    for row in c.execute(sql, keys):
                        need(row[0] not in rows)
                        rows[row[0]] = row
            need(db.number(ts[0][0], db.MAX_TIME) <= self.clock())
            self.rows = rows
            self.version = version
        need(identity(self.path) == self.identity)
        end = db.number(self.clock(), db.MAX_TIME)
        need(end >= stamp)
        self.last = end
        out = {}
        for slot, ref in self.slots.items():
            row = self.rows.get(ref[0])
            expires, taken = ref[-2:]
            state = "unknown"
            if row and row[:-1] == ref and row[-1] in STATES and stamp >= taken:
                state = row[-1]
                if state == "taken" and end >= expires:
                    state = "expired"
            if state not in ("taken", "unknown"):
                self.ended.setdefault(slot, state)
            out[slot] = [slot, taken, expires, stamp, self.ended.get(slot, state)]
        return out


def stream(path, slot, receipt, period, renew, follow, html, send):
    need(1 <= period <= renew <= 60000)
    with closing(Reader(path, {slot: receipt})) as reader:
        previous_stamp = None
        while True:
            p = reader.read()[slot]
            if (
                previous_stamp is None
                or p[4] != "taken"
                or p[3] - previous_stamp >= renew
            ):
                send(encode(p, html))
                previous_stamp = p[3]
            if not follow or p[4] != "taken":
                break
            time.sleep(min(period, max(1, p[2] - db.now())) / 1000)


def main():
    if sys.argv[1:2] in (["--help"], ["-h"]):
        print(
            "Use recall --db PATH --file TAKE.json --ticket SLOT [--follow] [--html] to monitor an existing grant."
        )
    if sys.argv[1:2] != ["recall"]:
        return previous.main()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("recall", choices=["recall"])
    p.add_argument("--db", type=Path, required=True)
    p.add_argument("--file", type=Path, required=True)
    p.add_argument("--ticket", required=True)
    p.add_argument("--follow", action="store_true")
    p.add_argument("--html", action="store_true")
    p.add_argument("--check-ms", type=int, default=20)
    p.add_argument("--renew-ms", type=int, default=200)
    a = p.parse_args()
    try:
        receipt = previous.offers.cli.load(a.file)
        stream(
            a.db,
            a.ticket,
            receipt,
            a.check_ms,
            a.renew_ms,
            a.follow,
            a.html,
            lambda s: print(s, flush=True),
        )
    except ERRORS:
        print(
            '{"action":"hide","error":"refresh private receipt and ledger"}',
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
