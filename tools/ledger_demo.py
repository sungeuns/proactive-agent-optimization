"""Price history and checkout simulation. No HTTP or remote notification."""

import tempfile
from pathlib import Path
from unittest.mock import patch

from tools import ledger_sale as watch
from tools.next_demo import BASE, event, grant


def packet(rows, offset=30):
    notice = event(9, BASE + offset - 3, BASE + offset)
    notice["history"] = {
        "v": 1,
        "instance": notice["offer"]["instance"],
        "since": BASE - 60,
        "closed": [[BASE + start, price] for start, price in rows],
    }
    return notice


class Cart:
    def __init__(self, message):
        self.message = message
        self.traffic = []

    def __call__(self, path, key, body):
        fields = {
            "offerwatch-next": self.message["offer"],
            watch.FIELD: self.message["history"],
        }
        return watch.c.compact({"items": [{"extensions": fields}]}), None


def checkout(fetch, key, policy, active):
    active()
    fetch("/add-item", None, None)
    return [97500, 2500, 0, 100000], None


def demo():
    cases = {
        "none": [],
        "too_expensive": [(10, 97501)],
        "matched": [(10, 97500)],
        "matched_then_expensive": [(10, 97500), (20, 97501)],
    }
    stamp = BASE
    outcomes = {}
    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.object(watch.c, "millis", lambda: stamp * 1000),
        patch.object(watch.n.k.s, "quote", checkout),
    ):
        for name, rows in cases.items():
            outcomes[name] = {}
            for first in watch.MODES:
                home = Path(tmp) / (name + first)
                stamp = BASE
                watch.begin(home, grant(), first)
                stamp += 30
                msg = packet(rows)
                reply = watch.hear(home, msg, lambda _, msg=msg: Cart(msg))
                outcomes[name][first] = reply["state"]
                watch.stop(home)
    return {"simulation": True, "decisions": outcomes}
