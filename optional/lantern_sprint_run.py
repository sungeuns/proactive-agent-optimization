"""Compare seller work while keeping all original Flash device and truth paths."""

import sqlite3
import sys
import tempfile
from contextlib import closing
from functools import partial
from unittest.mock import patch

from . import lantern_flash_fast as baseline
from . import lantern_flash_run as run
from . import lantern_flash_warm as warm
from .lantern_flash_run import ROOT, base, canonical, route
from .lantern_sprint_worker import worker

check = route.check
EXTRA = (
    "tools/lantern_sprint_cart.php",
    "optional/lantern_sprint_worker.php",
    "optional/lantern_sprint_worker.py",
    "optional/lantern_sprint_run.py",
    "research/lantern-sprint-plan.ko.md",
)


def sources():
    return baseline.sources() | {p: base.digest((ROOT / p).read_bytes()) for p in EXTRA}


def verify_costs(proofs, state, started, initial_queries):
    """Never count the shared boot twice. Later addresses have one POST and no add."""
    result = []
    end = started
    for i, p in enumerate(proofs):
        route.fields(p, "cart at end queries sizes adds series zone sample")
        add = int(i == 0)
        check(
            p["series"] == state["series"]
            and route.number(p["queries"])
            and type(p["adds"]) is int
            and p["adds"] == add
            and type(p["sizes"]) is list
            and len(p["sizes"]) == 1 + 2 * add
            and all(route.number(n) for n in p["sizes"])
            and type(p["at"]) is int
            and type(p["end"]) is int
            and end <= p["at"] <= p["end"]
        )
        end = p["end"]
        queries = p["queries"] - add * initial_queries
        check(queries > 0)
        result.append({"queries": queries, "sizes": p["sizes"], "adds": add})
    return result


def publish(process, path, oracle):
    """Lab edits only. Require consecutive saved revisions, never replay a packet."""
    check(path.absolute() == path.resolve() and not path.is_symlink())
    check(oracle.pid == process.pid == 10 and oracle.sku == process.sku == "LOC01")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE IF NOT EXISTS sprint(one INTEGER PRIMARY KEY, token TEXT, record BLOB)"
        )
        row = db.execute("SELECT token, record FROM sprint WHERE one=1").fetchone()
        previous = route.tap.peak.decode(row[1]) if row else None
        old = previous["state"] if row else None
        started = route.now()
        with patch.object(process, "call", partial(process.call, quote=True)):
            state, until, signal, count = route.read(process)
        check(signal[1] and (not row or (signal[0] == row[0] and signal[1] != row[0])))
        samples = list(route.targets(old, state).values())
        proofs = process.carts(samples)
        check(type(proofs) is list and [p["sample"] for p in proofs] == samples)
        checks = verify_costs(proofs, state, started, count)
        meta = {"queries": [count], "until": until, "checks": checks}
        limit = min(started + 5000, until * 1000)
        if proofs:
            again, boundary, current, sql = route.read(process)
            check(state == again and signal == current and until == boundary)
            meta["queries"].append(sql)
            limit = min(limit, proofs[0]["at"] + route.MAX_AGE)
        packet = {
            "profile": route.PROFILE,
            "seq": previous["seq"] + 1 if row else 1,
            "at": started,
            "state": state,
            "expires": limit,
            "receipts": [
                {k: p[k] for k in ("cart", "at", "end", "zone", "sample")}
                for p in proofs
            ],
        }
        route.verify(old, packet, route.now())
        db.execute(
            "INSERT OR REPLACE INTO sprint VALUES(1,?,?)",
            (signal[1], route.encode(packet)),
        )
        return packet, meta


def measure():
    before = sources()
    original = run.process
    stats = []

    def process(site, *args):
        with (
            worker(site) as proc,
            patch.object(route, "publish", partial(publish, proc)),
        ):
            trial = original(site, *args)
            stats.extend(proc.stats)
            return trial

    with patch.object(run, "runner", warm), patch.object(run, "process", process):
        record = run.measure(True)
    check(before == sources())
    return {"sources": before, "record": record, "stats": stats}


def save(data):
    with tempfile.NamedTemporaryFile(
        prefix="ow-sprint-", suffix=".json", delete=False
    ) as file:
        file.write(canonical(data))
        print(file.name)


if __name__ == "__main__":
    check(sys.argv[1:] == ["--measure"])
    save(measure())
