"""One worker with a live producer and a loopback-only, temporary WooCommerce store."""

import json
import os
import socket
import sys
import tempfile
import threading
import time
from itertools import product
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_crossing_woo_live as lab
from .catch_renew_crossing_woo_live import clock, need, runtime, shop

MS = 1_000_000
SCENES = ("back", "front", "mixed", "stock")
ARMS = ("fifo", "fit", "edf", "wrong")


def fixture(scene, rep):
    cases = list(product(shop.ZONES, shop.SKUS))[:: -1 if rep else 1]
    goods = [x for x in cases if x[1] not in ("OW-C", "OW-H")]
    urgent = list(range(280, 581, 60))
    patient = list(range(1350, 1451, 20))
    if scene == "stock":
        goods = [x for x in cases if x not in goods] + goods
        times = [220, 260, 300, 340] + [v + 60 for v in patient + urgent]
    elif scene == "mixed":
        times = [v for row in zip(patient, reversed(urgent), strict=True) for v in row]
    elif scene == "back":
        times = patient + urgent
    else:
        need(scene == "front")
        times = urgent + patient
    return [
        (i * 15 * MS, z, k, t * MS)
        for i, ((z, k), t) in enumerate(zip(goods, times, strict=True))
    ]


def select(waiting, arrived, now, arm):
    if arm == "fifo":
        return min(waiting)
    ready = [
        (arrived[i]["hint"], i) for i in waiting if now + 45 * MS < arrived[i]["hint"]
    ]
    if not ready:
        return None
    if arm == "fit":
        return min(i for _, i in ready)
    return min(ready)[1]


def wave(ctx, rep, scene, arm):
    schedule = fixture(scene, rep)
    lock = threading.Condition()
    arrived = []
    waiting = set()
    work = []
    start = clock() + 10 * MS

    def produce():
        for i, (release, zone, sku, deadline) in enumerate(schedule):
            hint = (
                None
                if arm == "fifo"
                else schedule[-1 - i][3]
                if arm == "wrong"
                else deadline
            )
            while (delay := start + release - clock()) > 0:
                time.sleep(delay / 1e9)
            with lock:
                arrived.append(
                    {"at": clock() - start, "zone": zone, "sku": sku, "hint": hint}
                )
                waiting.add(i)
                lock.notify()

    producer = threading.Thread(target=produce)
    producer.start()
    try:
        while len(work) < len(schedule):
            with lock:
                while True:
                    chosen = clock() - start
                    index = select(waiting, arrived, chosen, arm) if waiting else None
                    diagnostic = index is None and len(arrived) == len(schedule)
                    if diagnostic:
                        index = min(waiting)
                    if index is not None:
                        break
                    need(lock.wait(timeout=10))
                waiting.remove(index)
                req = arrived[index]
            begin = clock() - start
            row = lab.run_one(ctx, "one", req["sku"], req["zone"], 0)
            end = clock() - start
            work.append(
                {
                    "index": index,
                    "select": chosen,
                    "begin": begin,
                    "end": end,
                    "row": row,
                    "diagnostic": diagnostic,
                }
            )
    finally:
        producer.join()
    wall = clock() - start
    print(rep, scene, arm, round(wall / 1e6), file=sys.stderr, flush=True)
    return {"scene": scene, "arm": arm, "requests": arrived, "work": work, "wall": wall}


def study(root, rep):
    with lab.service(root) as ctx:
        ask, meta, _, _, log = ctx
        lab.run_one(ctx, "one", "OW-A", "04524", 0)
        need(len(log.read_text().splitlines()) == 1)
        order = list(product(SCENES, ARMS))[:: -1 if rep else 1]
        meta["waves"] = [wave(ctx, rep, s, a) for s, a in order]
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
        result = [study(root, rep) for rep in range(2)]
    print(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    main()
