"""Replay four private support grants using one temporary local merchant ledger."""

import argparse
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from . import offerwatch_renew_firstrecall as recall

db = recall.db


def rehearse(path, html=False, clock=db.now):
    until = clock() + 30000
    db.create(path, 5000, 2, 2, until, ttl=20000, clock=clock)
    entries = [
        [f"C{i}", *r, until]
        for i, r in enumerate(recall.previous.offers.cli.SAMPLE["requests"])
    ]

    def call(op, **body):
        return db.transact(path, op, body, clock)

    call("batch", entries=entries, policy="maximum")
    tickets = {f"slot{i}": call("take", cart=f"C{i}") for i in range(2, 6)}
    with closing(recall.Reader(path, tickets, clock)) as watch:
        first = watch.read()
        recall.need(all(row[-1] == "taken" for row in first.values()))
        yield from (recall.encode(row, html) for row in first.values())
        call("revise", revision=0, budget=5000, stockA=1, stockB=1)
        latest = watch.read()
        recall.need(
            [row[-1] for row in latest.values()]
            == ["taken", "taken", "revoked", "revoked"]
        )
        for k, row in latest.items():
            if first[k][-1] != row[-1]:
                yield recall.encode(row, html)


def main():
    if sys.argv[1:2] in (["--help"], ["-h"]):
        print(
            "Run recall-demo [--html] for a local temporary ledger replay. No network or payment."
        )
    if sys.argv[1:2] and sys.argv[1] != "recall-demo":
        return recall.main()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("recall-demo", nargs="?")
    p.add_argument("--html", action="store_true")
    a = p.parse_args()
    try:
        with tempfile.TemporaryDirectory() as td:
            for line in rehearse(Path(td) / "merchant.db", a.html):
                print(line, flush=True)
    except recall.ERRORS:
        print('{"action":"hide","error":"unable to complete demo"}', file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
