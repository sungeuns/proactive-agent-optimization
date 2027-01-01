"""Local synthetic clock. Edit the shop record while the watching process is running."""

import os
import tempfile
from pathlib import Path
from unittest.mock import patch

from tools import shift as s
from tools.agenda_demo import BASE, Local, offer, policy


def snapshot(seq, now, start):
    return {
        "format": s.FORMAT,
        "product": 11,
        "sku": "LEAD-B",
        "origin": s.c.LAB,
        "revision": seq,
        "saved_ms": now,
        "start": start,
    }


def replace(folder, packet):
    temp = folder / "pending"
    with temp.open("xb") as out:
        os.fchmod(out.fileno(), 0o600)
        out.write(s.c.compact(packet))
    temp.replace(folder / "11.json")


def trial(moves, *, restart=False):
    moment = BASE * 1000
    start = BASE + 20
    end = start + 12
    edits = [(BASE + 2, BASE + 10), (BASE + 4, start)]

    class Fake:
        def __init__(self, folder):
            self.folder = folder

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

        def wait(self, timeout):
            nonlocal moment
            moment += round(timeout * 1000)
            if edits and moment >= edits[0][0] * 1000:
                old, next_at = edits.pop(0)
                replace(self.folder, snapshot(2 - len(edits), old * 1000, next_at))
                return {11}
            return set()

    def shop(_):
        return Local(offer(moment // 1000, start, end) | {"extensions": []})

    def cart(fetch, p, active):
        active()
        return (
            [97500, 2500, 0, 100000],
            {
                "product": 11,
                "sku": "LEAD-B",
                "start": start,
                "end": end,
                "unit": 97500,
                "read": moment // 1000,
            },
            moment,
        )

    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.object(s.c, "millis", lambda: moment),
        patch.object(s.a, "quote", cart),
    ):
        root = Path(tmp).resolve()
        home = root / "user"
        folder = root / "store"
        folder.mkdir(mode=0o700)
        s.begin(home, policy() | {"reads": 2, "cadence": 40}, folder, moves)

        def run(once=False):
            return s.serve(home, shop, once=once, watcher=Fake, trace=True)

        if restart:
            run(True)
            Fake(folder).wait(2)
            Fake(folder).wait(2)
            moment += 1000
        out = run()
        duplicate = run()
        return {
            "second_s": out["checks"][-1]["at"] // 1000 - BASE,
            "reads": out["reads"],
            "carts": out["spent"],
            "alerts": len(out["alerts"]),
            "again": len(duplicate["alerts"]),
            "revisions": [r["revision"] for r in out["changes"]],
        }


def demo():
    return {
        "simulation": True,
        "posted_s": 10,
        "changed_to_s": 20,
        "ends_s": 32,
        "fixed": trial(0),
        "once": trial(1),
        "latest": trial(4),
        "restart": trial(4, restart=True),
    }
