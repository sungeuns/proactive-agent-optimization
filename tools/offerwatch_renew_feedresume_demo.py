"""Offline replay into a disposable DB. This path takes no DB argument or URL."""

import sys
import tempfile
from pathlib import Path

from . import offerwatch_renew_feedresume as watch
from . import offerwatch_renew_nowfeed_cli as merchant
from .offerwatch_renew_dailywatch import decode, fields, require
from .offerwatch_renew_offercheck import encode


def replay(raw):
    rows = decode(raw)
    require(type(rows) is list and 0 < len(rows) <= 32)
    cases = []
    with tempfile.TemporaryDirectory() as folder:
        for i, r in enumerate(rows):
            fields(r, "route start offer back")
            path = Path(folder) / (str(i) + ".db")

            def go(op, event, path=path):
                return watch.apply(path, op, event, lambda: event["quote"]["at"])

            require(go("enroll", r["start"])["status"] == "registered")
            offer = go("check", r["offer"])
            require(offer["status"] == "pending")
            # Check persists, no seen message. The restart submits a fresh current quote.
            fresh = go("check", r["back"])
            old = offer["ticket"]["entry"]
            entry = None
            receipt = None
            if fresh["status"] == "pending":
                entry = fresh["ticket"]["entry"]
                receipt = watch.apply(
                    path, "seen", fresh["ticket"], lambda r=r: r["back"]["quote"]["at"]
                )
                require(receipt == {"status": "seen"})
                require(go("check", r["back"])["status"] == "settled")
            else:
                require(fresh["status"] == "high")
            require(watch.apply(path, "retire", {}) == {"status": "retired"})
            cases.append(
                {
                    "route": r["route"],
                    "start_entry": old,
                    "current_entry": entry,
                    "now": fresh.get("amount"),
                    "action": (
                        "closed"
                        if entry is None
                        else "recover"
                        if entry == old
                        else "new"
                    ),
                }
            )
    return cases


def main():
    if sys.argv[1:2] == ["build"]:
        return merchant.main()
    if sys.argv[1:] == ["demo"]:
        try:
            out = replay(sys.stdin.buffer.read(65537))
            sys.stdout.buffer.write(encode(out) + b"\n")
            return 0
        except (*watch.qp.BAD, OSError, watch.sqlite3.Error):
            print("hold", file=sys.stderr)
            return 2
    if sys.argv[1:2] == ["enroll"]:
        # Avoid reserving the DB name for an expired or mismatched registration.
        try:
            op, path = sys.argv[1:]
            event = decode(sys.stdin.buffer.read(65537))
            watch.baseline(event, watch.stamp())
            out = watch.apply(path, op, event)
            sys.stdout.buffer.write(encode(out) + b"\n")
            return 0
        except (*watch.qp.BAD, OSError, watch.sqlite3.Error):
            print("hold", file=sys.stderr)
            return 2
    return watch.main()
