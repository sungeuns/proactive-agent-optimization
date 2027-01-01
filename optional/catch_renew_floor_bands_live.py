"""Untrusted rate estimates change timing only. Each watcher still sends one request."""

import json
import queue
import sys
import time
from itertools import product
from unittest.mock import patch

from . import catch_renew_floor_live as old
from .catch_renew_floor_live import (
    MS,
    PROBE,
    REQUEST,
    SKU,
    ZONE,
    lab,
    need,
    sleep_until,
    wire,
)


def schedule(rep, mode):
    order = list(product([0, 1, 100, 500], ["spread", "later", "bands"]))
    return [
        (seed, "html" if seed == 2 else "ld", error, arm)
        for seed in (2, 3)
        for error, arm in order[:: 1 if seed == 2 else -1]
    ]


def trial(ctx, pairs, screen, pool, rep, seed, fmt, error, arm):
    ask = ctx[0]
    caps = old.profile("rare", seed)
    slate = ask("shelf", op="timed", ends={SKU: 3}, **old.configuration(4000, "rare"))
    board = old.publish(slate["catalog"][SKU], fmt, 4000 + error)
    start = slate["base"] * 1000 * MS

    def now():
        return time.time_ns() - start

    public = ask("shelf", op="public")
    check = lab.run_one(ctx, "one", SKU, ZONE, 0)
    waiting = queue.Queue()
    decisions, requests, frames, work, issued = [], [], [], [], []

    def producer():
        timers = []
        for i, (server, client) in enumerate(pairs):
            server.send(board)
            unit, shipping, end = old.parse(client.recv(8192), fmt)
            need(end == slate["base"] + 3)
            gap = max(0, unit + shipping - caps[i])
            slot = 391 * i // 1999
            if arm == "later" and gap:
                slot += 450
            if arm == "bands":
                slot = 28 * min(13, gap.bit_length()) + i % 28
            t = now()
            decisions.append([i, slot, t])
            timers.append((max(t, (100 + slot) * MS), i))
        for due, i in sorted(timers):
            sleep_until(start + due)
            server, client = pairs[i]
            client.send(REQUEST)
            need(server.recv(256) == REQUEST)
            requests.append([i, 1, now()])
            waiting.put(i)

    def consumer():
        while now() < 1600 * MS:
            i = waiting.get(timeout=2)
            begin = now()
            if begin >= 1600 * MS:
                break
            reply = lab.run_one(ctx, "one", SKU, ZONE, 0)
            end = now()
            server, client = pairs[i]
            server.send(wire(reply["bill"]))
            bill = json.loads(client.recv(2048))
            returned = now()
            ok = (
                returned < 1600 * MS
                and bill["status"] == 201
                and bill["total"] <= caps[i]
            )
            work.append([i, 1, begin, end, returned, reply, ok])
            if i == PROBE and ok and (chosen := now()) < 1600 * MS:
                hint = screen.send(str(bill["total"]), 1170)
                issued.append([chosen, now(), hint])

    need(now() < 0 and screen.state() == "blank")
    sleep_until(start)
    tasks = [pool.submit(f) for f in (consumer, producer)]
    for j in range(155):
        sleep_until(start + j * 20 * MS)
        frames.append([now(), screen.state()])
    for t in tasks:
        t.result()
    after = lab.run_one(ctx, "one", SKU, ZONE, 0)
    need(screen.state() == "blank")
    print(
        seed,
        error,
        arm,
        len(work),
        sum(r[-1] for r in work),
        file=sys.stderr,
        flush=True,
    )
    return {
        "scene": "bands",
        "fmt": fmt,
        "arm": arm,
        "seed": seed,
        "error": error,
        "slate": slate,
        "public": public,
        "check": check,
        "after": after,
        "boards": [board.decode()],
        "change": None,
        "decisions": decisions,
        "requests": requests,
        "work": work,
        "frames": frames,
        "issued": issued,
        "revoked": [],
    }


if __name__ == "__main__":
    need(sys.argv[1:] == ["bands"])
    with patch.object(old, "schedule", schedule), patch.object(old, "trial", trial):
        old.main("first")
