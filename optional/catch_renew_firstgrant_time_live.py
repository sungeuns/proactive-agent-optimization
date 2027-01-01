"""Burst timing with actual per-process replies over private local pipes."""

import json
import selectors
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path

from . import catch_renew_firstgrant_race_live as race

clock = time.monotonic_ns
db, need = race.db, race.need
MODULE = "optional.catch_renew_firstgrant_time_live"
ROUTES = ("direct", "serial", "batch")


def sources():
    return race.sources() | {
        str(f.relative_to(race.ROOT)): sha256(f.read_bytes()).hexdigest()
        for f in [
            Path(__file__),
            race.ROOT / "research/catch-renew-firstgrant-time-plan.ko.md",
        ]
    }


def worker():
    race.emit("ready")
    for line in sys.stdin:
        route, start, path, body = json.loads(line)
        wait = start - clock()
        if wait > 0:
            time.sleep(wait / 1e9)
        t = clock()
        if route == "direct":
            reply = db.transact(Path(path), "batch", body)["results"][0]
        else:
            race.emit(body)
            reply = json.loads(sys.stdin.readline())
        race.emit([t - start, clock() - start, reply])


def send(p, value):
    p.stdin.write(json.dumps(value) + "\n")
    p.stdin.flush()


def trial(workers, path, route, repeat):
    deadline = db.now() + 60000
    db.create(path, 60000, 12, 12, deadline)
    packets = [race.batch("C0" if repeat else f"C{i}", deadline) for i in range(12)]
    start = clock() + 50000000
    for p, packet in zip(workers, packets, strict=True):
        send(p, [route, start, str(path), packet])
    if route != "direct":
        with selectors.DefaultSelector() as events:
            for i, p in enumerate(workers):
                events.register(p.stdout, selectors.EVENT_READ, i)
            group = {}
            while events.get_map():
                ready = events.select(timeout=10)
                need(ready)
                for key, _ in ready:
                    events.unregister(key.fileobj)
                    body = json.loads(key.fileobj.readline())
                    need(body == packets[key.data])
                    if route == "serial":
                        reply = db.transact(path, "batch", body)["results"][0]
                        send(workers[key.data], reply)
                    else:
                        row = body["entries"][0]
                        need(group.setdefault(row[0], row) == row)
            if route == "batch":
                answers = db.transact(
                    path,
                    "batch",
                    {"entries": list(group.values()), "policy": "maximum"},
                )["results"]
                mapped = {r["cart"]: r for r in answers}
                for p, body in zip(workers, packets, strict=True):
                    send(p, mapped[body["entries"][0][0]])
    results = [json.loads(p.stdout.readline()) for p in workers]
    return {
        "route": route,
        "same": repeat,
        "clocks": results,
        "ledger": db.transact(path, "report", {})["campaign"],
    }


def study():
    trials = []
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
        workers = []
        for _ in range(12):
            p = stack.enter_context(
                subprocess.Popen(
                    [sys.executable, "-B", "-S", "-m", MODULE, "worker"],
                    cwd=race.ROOT,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    text=True,
                )
            )
            stack.callback(race.stop, p)
            workers.append(p)
        need(all(json.loads(p.stdout.readline()) == "ready" for p in workers))
        for i in range(6):
            routes = ROUTES[i % 3 :] + ROUTES[: i % 3]
            for same in (bool(i % 2), not bool(i % 2)):
                for route in routes:
                    trials.append(
                        trial(workers, Path(tmp) / str(len(trials)), route, same)
                    )
        for p in workers:
            p.stdin.close()
            need(p.wait(timeout=10) == 0)
    return {"sources": sources(), "trials": trials}


if __name__ == "__main__":
    if sys.argv[1:] == ["worker"]:
        worker()
    else:
        race.emit(study())
