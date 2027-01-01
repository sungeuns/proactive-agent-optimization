"""Counterbalanced second trial. Only the fourth channel changes."""

import sys
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from tools.offerwatch_renew_cartbell import Publisher
from tools.offerwatch_renew_cartbell_timing import schedule

from . import catch_renew_cartbell_capture as origin
from .catch_renew_cartbell_capture import ROOT, need, now, old, read, send, wait

FILES = [
    "research/catch-renew-cartbell-directed-plan.ko.md",
    "optional/catch_renew_cartbell_directed.py",
    "tools/offerwatch_renew_cartbell_timing.py",
]


def sources():
    return origin.sources() | {
        k: old.lab.digest((ROOT / k).read_bytes()) for k in FILES
    }


def plan(mode):
    rows = origin.plan(mode)
    for row in rows:
        if row[1] == "rename":
            row[4] = False
    return rows


def sequence(agent, shop, market, mode):
    writers = [Publisher(**market) for _ in range(4)]
    rows = []
    with ThreadPoolExecutor(max_workers=1) as tx:
        jobs = []

        def publish(i, action, data, hold=0):
            writer = writers[i]
            stamp = time.time_ns() // 1000000
            seq = writer.last.revision + 1 if writer.last else 1
            packet = writer.issue(seq, stamp, action, data)
            meta = {
                "i": i,
                "seq": seq,
                "stamp": stamp,
                "ready": now(),
                "hold": hold,
                "bytes": len(packet),
                "action": action,
                "data": data,
            }
            row["packets"].append(meta)
            jobs.append(
                tx.submit(
                    send, agent, i, packet, meta["ready"] + lag * 1000 + hold, meta
                )
            )

        for item in plan(mode):
            _name, op, delay, lag, pause, lost = item
            request = (
                max(now(), rows[-1]["store"]["after"] + delay * 1000) if rows else now()
            )
            row = {"step": item, "packets": [], "target": request}
            if pause:
                due = schedule("increase", request + 120000, lag, 40)
                wait(min(request, due))
                publish(3, "withdraw", [], max(0, due - now()))
            wait(request)
            row["ask"] = now()
            shop.stdin.write((op + "\n").encode())
            shop.stdin.flush()
            result = row["store"] = read(shop)
            row["received"] = now()
            need(result["op"] == op)
            for i in range(3, -1, -1) if mode == "repeat" else range(4):
                if i or not rows or (result["native"] and not lost):
                    publish(i, "check", [result["full" if i < 2 else "select"]])
            row["basket"] = read(shop)
            rows.append(row)
            for job in jobs:
                job.result()
            jobs.clear()
    return rows


def path(mode):
    need(mode in ("first", "repeat"))
    return ROOT / f"results/measured/catch-renew-cartbell-directed-{mode}.json"


def measure(mode):
    before = sources()
    with patch.object(origin, "sequence", sequence):
        result = origin.measure(mode)
    old.exact(before, sources())
    result["sources"] = before
    return result


if __name__ == "__main__":
    for name in sys.argv[1:]:
        dest = path(name)
        need(not dest.exists())
        raw = old.lab.canonical(measure(name))
        with dest.open("xb") as f:
            f.write(raw)
        print(name, old.lab.digest(raw), flush=True)
