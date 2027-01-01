"""Instrument only the lab input. All three policies see the same public snapshot."""

import importlib.util
import json
import os
import sys
import time
from pathlib import Path


def run(app, db, csv, mode, log):
    sys.path.insert(0, app)
    from tools import offerwatch_renew_roster as kit

    with Path(log).open("a", encoding="ascii") as measure:
        serve(kit, db, csv, mode, measure)


def serve(kit, db, csv, mode, measure):
    print(json.dumps({"start": os.getpid()}), file=measure, flush=True)
    parse = kit.parse
    original = kit.stable
    start = 0

    def load(path):
        nonlocal start
        start = time.perf_counter_ns()
        return original(path)

    def observe(text):
        data = parse(text)
        print(
            json.dumps([len(text) + 1, time.perf_counter_ns() - start, os.getpid()]),
            file=measure,
            flush=True,
        )
        return data

    kit.stable = load
    kit.parse = observe
    if mode == "checks":
        if importlib.util.find_spec("tools.offerwatch_renew_cartchecks"):
            from tools.offerwatch_renew_cartchecks import Session

            session = Session(db, csv)
        else:
            session = kit.Session(db, csv)
    else:

        class Baseline(kit.Session):
            def query(self):
                region, items = kit.parse(kit.stable(self.path)[0])
                with kit.device(self.db) as d:
                    kit.need(d["region"] == region)
                    source = sorted(d["watches"] if mode == "tracked" else items)
                    return kit.p.pack([[sku, *items[sku][-1]] for sku in source])

        kit.need(mode in ("all", "tracked"))
        session = Baseline(db, csv)
    kit.rpc.serve(session, sys.stdin.buffer, sys.stdout.buffer)


if __name__ == "__main__":
    run(*sys.argv[1:])
