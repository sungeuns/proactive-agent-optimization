"""Offline replay of a seller-approved start signal. No external inputs."""

import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.lantern_knock_store import Watch

KEY = ("sample-shop", "demo-grant", "LEAD-B")


def demo():
    event = {"sku": KEY[2], "seq": 42}
    with closing(sqlite3.connect(":memory:")) as db:
        w = Watch.enroll(db, *KEY, 0, 10000, allowed=True)
        initial = w.state()["due"]
        w.signal(KEY[0], "start", event, 2000, allowed=True)
        advanced = w.state()["due"]
        ticket = w.claim(2000, allowed=True)
        # Synthetic first observation has no qualifying price yet.
        w.finish(ticket, 2100, 6000, allowed=True)
        resumed = Watch(db, *KEY)
        duplicate = resumed.signal(KEY[0], "start", event, 2200, allowed=True)
        older = resumed.signal(KEY[0], "start", dict(event, seq=41), 2300, allowed=True)
        next_due = resumed.state()["due"]
        ticket = resumed.claim(next_due, allowed=True)
        resumed.finish(ticket, 6600, candidate=True, allowed=True)
        state = resumed.state()
    with closing(sqlite3.connect(":memory:")) as db:
        w = Watch.enroll(db, *KEY, 0, 2000, allowed=True)
        ticket = w.claim(2500, allowed=True)
        reopened = Watch(db, *KEY)
        held = reopened.claim(2550, allowed=True) is None
        reopened.revoke()
        after_revoke = w.finish(ticket, 2600, candidate=True, allowed=True)
    return {
        "initial_ms": initial,
        "advanced_ms": advanced,
        "next_ms": next_due,
        "accepted_duplicate": duplicate,
        "accepted_older": older,
        "public_checks": state["used"],
        "cart_reserved": state["cart"],
        "held_on_reopen": held,
        "accepted_after_revoke": after_revoke,
        "execute": False,
        "notify": False,
    }


if __name__ == "__main__":
    if len(sys.argv) != 1:
        sys.exit("추가 입력 없이 실행하세요.")
    print(json.dumps(demo()))
