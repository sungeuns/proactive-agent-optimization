"""Synthetic quote arrivals on a single FIFO worker in an isolated, disposable shop."""

import asyncio
import json
import os
import socket
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_crossing_woo_live as lab
from .catch_renew_crossing_woo_live import clock, need, runtime, shop

WAVES = ("same", "mixed", "split")
ARMS = ("direct", "inflight", "grouped")


class Flights:
    """An event-loop-local table of outstanding public checks. Never retains answers."""

    def __init__(self):
        self.pending = {}

    def join(self, key, start):
        old = self.pending.get(key)
        if old is not None and not old.done():
            return old
        f = start(key)
        self.pending[key] = f

        def retire(done):
            if self.pending.get(key) is done:
                del self.pending[key]

        f.add_done_callback(retire)
        return f


async def wave(ctx, pool, flights, rep, name, arm):
    loop = asyncio.get_running_loop()
    pairs = list(product(shop.ZONES, shop.SKUS))
    order = (pairs * 4 if name == "mixed" else [pairs[0]] * 64)[:: -1 if rep else 1]
    width = 8 if name == "split" else 64
    work = []
    agents = []
    t = clock()

    def process(key):
        _, _, z, k, *_ = key
        began = clock() - t
        row = lab.run_one(ctx, "one", k, z, 0)
        ended = clock() - t
        job = len(work)
        work.append({"sku": k, "zone": z, "begin": began, "end": ended, "row": row})
        return job, row["bill"]

    def submit(key):
        return loop.run_in_executor(pool, process, key)

    for i in range(0, 64, width):
        gate = asyncio.Event()
        keys = [
            ("local", ctx[1]["change"]["at"], z, k, 1, "KRW", "public-guest")
            for z, k in order[i : i + width]
        ]
        # The full-group comparator is granted access to the whole current burst.
        grouped = {}

        async def agent(key, gate=gate, grouped=grouped):
            await gate.wait()
            arrival = clock() - t
            if arm == "direct":
                check = submit(key)
            elif arm == "inflight":
                check = flights.join(key, submit)
            else:
                check = grouped[key]
            index, bill = await asyncio.shield(check)
            return [arrival, clock() - t, index, dict(bill)]

        running = [asyncio.create_task(agent(k)) for k in keys]
        await asyncio.sleep(0)
        if arm == "grouped":
            grouped.update((k, submit(k)) for k in dict.fromkeys(keys))
        gate.set()
        agents.extend(await asyncio.gather(*running))
        need(not flights.pending)
    ns = clock() - t
    print(rep, name, arm, len(work), round(ns / 1e6), file=sys.stderr, flush=True)
    return {
        "rep": rep,
        "name": name,
        "arm": arm,
        "work": work,
        "agents": agents,
        "ns": ns,
    }


async def run(ctx):
    flights = Flights()
    rows = []
    with ThreadPoolExecutor(max_workers=1) as pool:
        for rep in range(2):
            direction = -1 if rep else 1
            for name in WAVES[::direction]:
                for arm in ARMS[::direction]:
                    rows.append(await wave(ctx, pool, flights, rep, name, arm))
    return rows


def study(root):
    with lab.service(root) as ctx:
        ask, meta, _, _, log = ctx
        lab.run_one(ctx, "one", "OW-A", "04524", 0)
        need(len(log.read_text().splitlines()) == 1)
        meta["runs"] = asyncio.run(run(ctx))
        meta["after"] = ask("shelf", op="public")
        meta["metrics"] = [json.loads(x) for x in log.read_text().splitlines()[1:]]
    return meta


def main():
    need(
        sys.argv[1:] == ["--run"]
        and socket.if_nameindex() == [(1, "lo")]
        and lab.HERE == Path("/lab/optional")
    )
    os.umask(0o077)
    root = runtime.HERE
    src = (root / "bootstrap.php").read_text()
    tag = "if ($role==='store_return')"
    need(src.count(tag) == 1)
    with tempfile.TemporaryDirectory() as tmp, patch.object(runtime, "HERE", Path(tmp)):
        (runtime.HERE / "bootstrap.php").write_text(src.replace(tag, shop.HOOK + tag))
        (runtime.HERE / "shelf.php").write_bytes(lab.SHELF.read_bytes())
        (runtime.HERE / "patch.php").write_bytes((root / "patch.php").read_bytes())
        result = study(root)
    print(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    main()
