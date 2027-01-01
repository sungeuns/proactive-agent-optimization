"""Offline rehearsal. One approved request, one durable receipt, no message transport."""

import argparse
import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from .basket_choice import estimate, verify_quote
from .variants import candidates, read, request, require, stamp, validate


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


class Once:
    """The caller supplies an already scoped lab source and current matching cart proofs."""

    def __init__(self, path, clock):
        self.path = path
        self.clock = clock

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            yield conn

    def start(self, local):
        request(local)
        with self.transaction() as db:
            require(self.clock() < stamp(local["expires"]))
            db.execute(
                "CREATE TABLE grant_once(id INTEGER PRIMARY KEY CHECK(id=1), request TEXT, state TEXT, notice TEXT, receipt TEXT)"
            )
            db.execute(
                "INSERT INTO grant_once VALUES(1,?,'open',NULL,NULL)", (encode(local),)
            )

    def state(self, db):
        row = db.execute(
            "SELECT request,state,notice,receipt FROM grant_once WHERE id=1"
        ).fetchone()
        local, state, notice, receipt = row
        return (
            json.loads(local),
            state,
            json.loads(notice) if notice else None,
            json.loads(receipt) if receipt else None,
        )

    def revoke(self):
        with self.transaction() as db:
            return (
                db.execute(
                    "UPDATE grant_once SET state='revoked' WHERE state='open'"
                ).rowcount
                == 1
            )

    def receipt(self):
        with self.transaction() as db:
            return self.state(db)[3]

    def accept(self, doc):
        with self.transaction() as db:
            local, state, old, _ = self.state(db)
            if state != "open":
                return state
            candidates(local, doc)
            if old and old["revision"] > doc["revision"]:
                return "behind"
            if old and old["revision"] == doc["revision"]:
                require(old == doc)
            db.execute("UPDATE grant_once SET notice=?", (encode(doc),))
            if self.clock() >= min(stamp(local["expires"]), stamp(doc["until"])):
                return "expired"
            return "open"

    def decide(self, doc, proofs):
        with self.transaction() as db:
            local, state, latest, _ = self.state(db)
            if state != "open":
                return state
            if latest is None or encode(latest) != encode(doc):
                return "behind"
            until = min(stamp(local["expires"]), stamp(latest["until"]))
            if self.clock() >= until:
                return "expired"
            ranks = local["allowed"]
            require(type(proofs) is list and len(proofs) <= len(ranks))
            current = {r["sku"]: r for r in latest["items"]}
            seen = set()
            matches = []
            for q in proofs:
                require(type(q) is dict and type(q.get("sku")) is str)
                sku = q["sku"]
                require(sku in ranks and sku not in seen and sku in current)
                require(current[sku]["size"] == local["sizes"][sku])
                seen.add(sku)
                for key in ("total", "shipping", "discount"):
                    require(type(q.get(key)) is int)
                amount = q["total"] - q["shipping"] + q["discount"]
                verify_quote(q, sku, amount, local["coupon"], "required")
                if q["total"] <= local["ceiling"]:
                    matches.append((q["total"], ranks.index(sku), sku))
            if not matches:
                return "no_match"
            if local["preference"] == "priority":
                matches.sort(key=lambda x: x[1])
            else:
                matches.sort()
            total, _, sku = matches[0]
            chosen = {
                "sku": sku,
                "total": total,
                "revision": latest["revision"],
                "until": until,
            }
            db.execute(
                "UPDATE grant_once SET state='complete',receipt=? WHERE state='open'",
                (encode(chosen),),
            )
            if self.clock() >= until:
                db.rollback()
                return "expired"
            return "recorded"


def replay(local, doc, proofs, at):
    fixed = stamp(at)
    with TemporaryDirectory() as temp:
        file = Path(temp) / "once.db"

        def reopen():
            return Once(file, lambda: fixed)

        reopen().start(local)
        accepted = reopen().accept(doc)
        result = reopen().decide(doc, proofs)
        repeat = reopen().decide(doc, proofs)
        return {
            "notice": accepted,
            "first": result,
            "replay": repeat,
            "receipt": reopen().receipt(),
        }


def practice(local, doc, proofs, at):
    """Check offline files against one consistent fixture before simulating a receipt."""
    request(local)
    current = {v["sku"]: v for v in validate(doc)["items"]}
    require(type(proofs) is list)
    for q in proofs:
        require(type(q) is dict and type(q.get("sku")) is str and q["sku"] in current)
        v = current[q["sku"]]
        require(v["stock"] and doc["terms"] is not None)
        verify_quote(q, v["sku"], v["price"], local["coupon"], "required")
        require(
            estimate(v["price"], local["coupon"], doc["terms"])["use"] == q["total"]
        )
    return replay(local, doc, proofs, at)


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for key in ("local", "seller", "proofs"):
        cli.add_argument(key, type=Path)
    cli.add_argument("--at", required=True)
    args = cli.parse_args()
    try:
        print(
            json.dumps(
                practice(
                    read(args.local), read(args.seller), read(args.proofs), args.at
                )
            )
        )
    except (OSError, ValueError, RecursionError, sqlite3.Error):
        cli.error("Cannot verify this synthetic approval and quote set.")


if __name__ == "__main__":
    main()
