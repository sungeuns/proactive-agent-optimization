"""New cohort. The same single checkout thread either waits or starts early."""

import gzip
import queue
import sys
import time
from itertools import product
from unittest.mock import patch

from . import catch_renew_rateshift_live as lab
from .catch_renew_rateshift_live import LAST, MS, SKUS, ZONE, feed, need, sleep_until

PLAN = list(product(["html", "json"], ["full", "patch", "gap"], [False, True]))
ORDER = PLAN + PLAN[::-1]


def run(ctx, screen, pairs, pool, books, caps, scene, fmt, arm, early):
    old = lab.board(books["old"], 1)
    new = lab.board(books["now"], 3)
    start = time.time_ns() // MS + 120
    due = start + 3000
    parts = lab.material(old, new, due, fmt, arm)
    packets = [gzip.compress(p, compresslevel=6, mtime=0) for p in parts]
    frames = []
    work = []
    issued = []
    admits = []
    tickets = queue.SimpleQueue()

    def clock():
        return time.time_ns() - start * MS

    def receive():
        wait = []
        try:
            for sku, (server, client) in zip(SKUS, pairs, strict=True):
                ready = None
                for j, p in enumerate(packets):
                    server.send(p)
                    raw = gzip.decompress(client.recv(60000))
                    try:
                        ready, until = feed.accept(old, raw, fmt, start + clock() // MS)
                        need(ready == new and until == due and j == len(parts) - 1)
                        break
                    except feed.Refresh:
                        need(j == 0 and arm == "gap")
                        client.send(b"full")
                        need(server.recv(32) == b"full")
                want = feed.eligible(old, ready, sku, caps[sku])
                admits.append([clock(), want])
                if want:
                    if early:
                        tickets.put(sku)
                    else:
                        wait.append(sku)
            for sku in wait:
                tickets.put(sku)
        finally:
            tickets.put(None)

    def checkout():
        while (sku := tickets.get(timeout=4)) is not None:
            t = clock()
            if t >= 1600 * MS:
                break
            result = lab.lab.run_one(ctx, "one", sku, ZONE, 0)
            at = clock()
            accepted = (
                feed.confirm(
                    old,
                    new,
                    sku,
                    caps[sku],
                    result["bill"],
                    start + at // MS,
                    due,
                    consent=True,
                    seen=False,
                )
                and at < 1600 * MS
            )
            work.append([sku, t, at, result, accepted])
            if accepted and sku == LAST:
                need(result["bill"]["total"] == 98000)
                before = clock()
                hint = screen.send(LAST, 1170)
                issued.append([before, clock(), hint])

    need(clock() < 0 and screen.state() == "blank")
    sleep_until(start * MS)
    commit = pool.submit(checkout)
    parse = pool.submit(receive)
    for j in range(155):
        sleep_until((start + 20 * j) * MS)
        frames.append([clock(), screen.state()])
    parse.result()
    commit.result()
    need(
        screen.stable() == next(k for k, v in screen.templates.items() if v == "blank")
    )
    print(
        fmt,
        arm,
        early,
        round(work[0][1] / MS),
        round(admits[-1][0] / MS),
        round(work[-1][2] / MS),
        sum(x[-1] for x in work),
        file=sys.stderr,
        flush=True,
    )
    return {
        "early": early,
        "scene": scene,
        "fmt": fmt,
        "arm": arm,
        "start": start,
        "parts": lab.describe(parts),
        "admits": admits,
        "work": work,
        "issued": issued,
        "frames": frames,
    }


if __name__ == "__main__":
    original = lab.profile
    with (
        patch.object(lab, "SCHEDULE", [("drift", *x) for x in ORDER]),
        patch.object(lab, "trial", run),
        patch.object(lab, "profile", lambda _: original(2)),
    ):
        lab.main("first")
