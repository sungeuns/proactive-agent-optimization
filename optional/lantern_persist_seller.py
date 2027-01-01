"""Seller side of the source-gap experiment. SQLite only, no external endpoints."""

import argparse
import hashlib
import json
import sqlite3
import subprocess
import sys
from contextlib import ExitStack, closing, contextmanager
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/lantern-persist-seller-plan.ko.md"
OUT = ROOT / "results/lantern-persist-seller.json"
WIDTHS = (1, 2, 4, 8, 16)
CUTS = ("saved", "accepted", "confirmed")


class Seller:
    """Synthetic store where publishing a revision and recording its receipt can fail separately."""

    def __init__(self, db, peer, *, journal):
        self.db = db
        self.peer = peer
        self.journal = journal
        db.executescript("""
            CREATE TABLE IF NOT EXISTS offers(
                id INTEGER PRIMARY KEY,
                rev INTEGER NOT NULL,
                price INTEGER NOT NULL,
                confirmed INTEGER NOT NULL CHECK(0<=confirmed AND confirmed<=rev)
            );
            CREATE INDEX IF NOT EXISTS pending ON offers(id) WHERE confirmed<rev;
            CREATE TABLE IF NOT EXISTS jobs(
                id INTEGER, rev INTEGER, PRIMARY KEY(id,rev)
            );
        """)
        peer.execute("CREATE TABLE IF NOT EXISTS receipts(id INTEGER, rev INTEGER)")

    def change(self, item, price):
        """A synthetic store transaction. Price zero is a withdrawal."""
        if any(type(x) is not int for x in (item, price)) or item <= 0 or price < 0:
            raise ValueError("Invalid local update")
        with self.db:
            self.db.execute(
                "INSERT INTO offers VALUES(?,1,?,0) ON CONFLICT(id) DO UPDATE "
                "SET rev=rev+1, price=excluded.price",
                (item, price),
            )
            if self.journal:
                self.db.execute(
                    "INSERT INTO jobs SELECT id, rev FROM offers WHERE id=?", (item,)
                )

    def pending(self):
        sql = (
            "SELECT id,rev FROM jobs ORDER BY id,rev"
            if self.journal
            else "SELECT id,rev FROM offers WHERE confirmed<rev ORDER BY id"
        )
        return self.db.execute(sql).fetchall()

    def accept(self, packet):
        # Only public item ID and revision leave the store in this model.
        with self.peer:
            self.peer.execute("INSERT INTO receipts VALUES(?,?)", packet)

    def confirm(self, packet):
        item, rev = packet
        if any(type(x) is not int or x <= 0 for x in packet):
            raise ValueError("Invalid confirmation")
        with self.db:
            if not self.db.execute(
                "UPDATE offers SET confirmed=max(confirmed,?) WHERE id=? AND rev>=?",
                (rev, item, rev),
            ).rowcount:
                raise ValueError("Unissued revision")
            if self.journal:
                self.db.execute("DELETE FROM jobs WHERE id=? AND rev=?", packet)

    def drain(self):
        batch = self.pending()
        for packet in batch:
            self.accept(packet)
            self.confirm(packet)
        return batch

    def receipts(self):
        return self.peer.execute(
            "SELECT id,rev FROM receipts ORDER BY rowid"
        ).fetchall()


@contextmanager
def store(folder=None, journal=False):
    def path(name):
        return ":memory:" if folder is None else Path(folder) / name

    with ExitStack() as stack:
        db, peer = (
            stack.enter_context(closing(sqlite3.connect(path(s))))
            for s in ("seller", "peer")
        )
        yield Seller(db, peer, journal=journal)


def checkpoint(s, cut):
    s.change(1, 297700)
    if cut == "saved":
        return
    (packet,) = s.pending()
    s.accept(packet)
    if cut == "accepted":
        return
    if cut != "confirmed":
        raise ValueError("Unknown cut")
    s.confirm(packet)


def recover(s):
    attempts = len(s.drain())
    packets = s.receipts()
    if not packets or set(packets) != {(1, 1)} or s.pending():
        raise ValueError("Recovery incomplete")
    return {"extra": attempts, "accepted": len(packets), "distinct": len(set(packets))}


def crashes(*, disk=False):
    result = {}
    for cut in CUTS:
        if not disk:
            with store() as s:
                checkpoint(s, cut)
                result[cut] = recover(s)
            continue
        with TemporaryDirectory(prefix="offer-seller-") as folder:
            command = (
                "import os,sys\n"
                "from optional.lantern_persist_seller import store,checkpoint\n"
                "with store(sys.argv[1]) as db:\n"
                "    checkpoint(db,sys.argv[2])\n"
                "    os._exit(70)"
            )
            r = subprocess.run(
                [sys.executable, "-B", "-c", command, folder, cut],
                cwd=ROOT,
                timeout=10,
                check=False,
            )
            if r.returncode != 70:
                raise ValueError("Worker did not terminate at selected cut")
            with store(folder) as s:
                result[cut] = recover(s)
    return result


def races():
    cases = []
    for pos in combinations(range(5), 2):
        early = iter("aA")
        late = iter("wbB")
        actions = "".join(next(early if i in pos else late) for i in range(5))
        with store() as s:
            s.change(1, 297700)
            (old,) = s.pending()
            for op in actions:
                if op == "w":
                    s.change(1, 0)
                    (new,) = s.pending()
                elif op.islower():
                    s.accept(old if op == "a" else new)
                else:
                    s.confirm(old if op == "A" else new)
            if s.pending() or s.db.execute(
                "SELECT price, confirmed FROM offers"
            ).fetchone() != (0, 2):
                raise ValueError("Withdrawal still pending")
            packets = s.receipts()
            cases.append(
                {"order": actions, "last": packets[-1][1], "max": max(packets)[1]}
            )
    return cases


def serialized():
    # One busy worker. A second unique job is suppressed. Only reconciliation can see the withdrawal.
    with store() as s:
        s.change(1, 297700)
        (first,) = s.pending()
        s.change(1, 0)
        s.accept(first)
        s.confirm(first)
        last = s.receipts()[-1][1]
        n = len(s.drain())
        return {"one_job": last, "extra": n, "reconciled": s.receipts()[-1][1]}


def burst(size, journal):
    with store(journal=journal) as s:
        for rev in range(1, size + 1):
            for item in range(1, 65):
                s.change(item, 0 if rev == size and item <= 4 else 302700 - rev)
        n = len(s.pending())
        batch = s.drain()
        seen = s.receipts()
        if batch != seen or s.pending():
            raise ValueError("Incorrect drain")
        newest = dict(seen)
        return {
            "pending": n,
            "attempts": len(batch),
            "latest": sum(v == size for _, v in seen),
            "withdrawn": sum(
                newest.get(k) == size and price == 0
                for k, price in s.db.execute("SELECT id,price FROM offers")
            ),
        }


def schedule(interval, journal=False, edges=()):
    """One public revision per second. Selection does not depend on price or on the agent."""
    stamps = []
    with store(journal=journal) as s:
        for now in range(65):
            if now < 64:
                s.change(1, 302700 + now)
            if now % interval == 0 or now in edges:
                stamps.extend((now, rev - 1) for _, rev in s.drain())
        if s.pending():
            raise ValueError("Unsent revision")
    return stamps


def observe(stamps, start, width, lag):
    def total(at):
        return 297700 if start <= at < start + width else 302700

    # No personal data in packets. The stale result uses an old copy of the public quote.
    fresh = causal = False
    stale = None
    for when, revision in stamps:
        active = total(when + lag) <= 300000
        if stale is None and total(revision) <= 300000:
            stale = not active
        causal |= revision >= start and active
        fresh |= active
    return int(fresh), int(bool(stale)), int(causal)


def windows(stamps):
    rows = {}
    for lag in (0, 1):
        hits = []
        stale = []
        triggered = []
        for width in WIDTHS:
            scores = [observe(stamps, start, width, lag) for start in range(48)]
            hits.append(sum(r[0] for r in scores))
            stale.append(sum(r[1] for r in scores))
            triggered.append(sum(r[2] for r in scores))
        rows[str(lag)] = {
            "hits": hits,
            "stale_first_hint": stale,
            "triggered": triggered,
        }
    return {"sends": len(stamps), "lag": rows}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def expedited(interval, public):
    sends = hits = stale = 0
    for width in WIDTHS:
        for start in range(48):
            edges = (start, start + width) if public else ()
            stamps = schedule(interval, edges=edges)
            _, late, found = observe(stamps, start, width, 1)
            hits += found
            stale += late
            sends += len(stamps)
    return {"attempts": sends, "triggered": hits, "stale_first_hint": stale}


def measure():
    return {
        "source": digest(Path(__file__).read_bytes()),
        "plan": digest(PLAN.read_bytes()),
        "checkpoints": crashes(),
        "races": races(),
        "serialized": serialized(),
        "bursts": {
            str(2**k): {
                label: burst(2**k, journal)
                for label, journal in (("journal", True), ("latest", False))
            }
            for k in range(9)
        },
        "windows": {
            **{"journal" + str(n): windows(schedule(n, True)) for n in WIDTHS},
            **{str(n): windows(schedule(n)) for n in WIDTHS},
        },
        "expedited": {
            str(n): {
                k: expedited(n, public)
                for k, public in (("matched", True), ("private", False))
            }
            for n in (16, 32, 64)
        },
    }


def verify(raw=None, *, disk=False):
    result = measure()
    payload = (json.dumps(result, sort_keys=True, indent=2) + "\n").encode("utf-8")
    if payload != (OUT.read_bytes() if raw is None else raw):
        raise ValueError("Seller evidence mismatch")
    if disk and crashes(disk=True) != result["checkpoints"]:
        raise ValueError("Process crash changed recovery")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--crash", action="store_true", help="Also exit three disposable SQLite workers"
    )
    args = parser.parse_args()
    doc = verify(disk=args.crash)
    print(
        "Seller revision races",
        sum(x["last"] < x["max"] for x in doc["races"]),
        len(doc["races"]),
    )
    print("Seller checkpoints", doc["checkpoints"])
    for name, row in doc["windows"].items():
        print(name, row["sends"], [sum(r["hits"]) for r in row["lag"].values()])
