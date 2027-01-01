"""Real SQLite races with a synthetic trusted timeline. No desktop or network."""

import argparse
import json
import multiprocessing
import platform
import signal
import sqlite3
import time
from collections import Counter
from contextlib import ExitStack, contextmanager
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import offerwatch_renew_pocket as watch
from tools import offerwatch_renew_show as show

SCOPE = ["shop-kr", "WX-101", "63122"]
TERMS = (
    (95000, 4000),
    (97000, 3001),
    (92000, 8000),
    (95000, 4000),
    (97000, 3001),
    (95000, 4000),
)
N = 8
EMPTY = {"status": "empty"}
STALE = {"status": "stale"}
CONNECT = sqlite3.connect


def need(condition):
    if not condition:
        raise AssertionError("unexpected race result")


def sheet(base, revisions):
    return (
        watch.postage.HEADER
        + "\n"
        + "".join(
            ",".join(
                map(str, [*SCOPE, i, base + i * 1000, *TERMS[i - 1], 1, base + 45000])
            )
            + "\n"
            for i in revisions
        )
    )


def confirm(path, base, revision=4):
    ask = watch.sync(path, sheet(base, [1, 2, 3, 4] if revision == 4 else [4, 5, 6]))
    need(ask["status"] == "ask" and ask["revision"] == revision)
    ready = watch.confirm(
        path,
        {
            "scope": SCOPE,
            "revision": revision,
            "checked": watch.now(),
            "ticket": ask["ticket"],
            "unit": 95000,
            "fee": 4000,
            "until": base + 45000,
            "available": True,
        },
    )
    need(ready["status"] == "ready" and ready["total"] == 99000)
    return ready


def seed(path):
    base = watch.now() - 7000
    watch.start(path, sheet(base, [1]), 100000, True)
    confirm(path, base)
    return base


def stamps():
    # A timer stands in for a trusted display witness. No pixel evidence here.
    samples = [watch.now()]
    while samples[-1] - samples[0] < 1000:
        time.sleep(0.025)
        samples.append(watch.now())
    need(all(0 < b - a <= 150 for a, b in pairwise(samples)))
    return samples


def expected(handle, samples):
    return {
        "status": "confirmed",
        "event": handle["event"],
        "revision": handle["message"]["revision"],
        "first": samples[0],
        "last": samples[-1],
        "count": len(samples),
        "gap": max(b - a for a, b in pairwise(samples)),
    }


def _worker(pipe):
    # Parent owns this fresh private pipe and supplies only generated test fixtures.
    def wait_here(value):
        pipe.send(value)
        pipe.recv()
        raise AssertionError("expected SIGKILL")

    class StopOnCommit(sqlite3.Connection):
        def commit(self):
            if fault == "trace" and self.in_transaction and self.total_changes:
                pipe.send(("write", watch.now()))
            if fault == "before":
                wait_here(fault)
            super().commit()
            if fault == "after":
                wait_here(fault)

    def connect(*args, **kwargs):
        return CONNECT(*args, **kwargs, factory=StopOnCommit)

    pipe.send("ready")
    while task := pipe.recv():
        path, op, args, fault = task
        func = {"claim": show.claim, "finish": show.finish}[op]
        with ExitStack() as stack:
            if fault in ("before", "after", "trace"):
                stack.enter_context(patch.object(sqlite3, "connect", connect))
            pipe.send((watch.now(), time.monotonic_ns()))
            result = func(path, *args)
            if fault == "owner":
                wait_here(result)
            pipe.send((result, time.monotonic_ns()))


def receive(pipe):
    need(pipe.poll(10))
    return pipe.recv()


@contextmanager
def worker():
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe()
    process = ctx.Process(target=_worker, args=(child,))
    process.start()
    child.close()
    try:
        need(receive(parent) == "ready")
        yield process, parent
    finally:
        if process.is_alive():
            try:
                parent.send(None)
            except (BrokenPipeError, OSError):
                pass
        parent.close()
        process.join(2)
        if process.is_alive():
            process.kill()
            process.join(3)
        process.close()


@contextmanager
def pool():
    with ExitStack() as stack:
        peers = [stack.enter_context(worker()) for _ in range(N)]
        need(len({proc.pid for proc, _ in peers}) == N)
        yield [pipe for _, pipe in peers]


def race(peers, path, op, *args, until=None):
    # Hold the writer lock until all workers have announced the call.
    db = CONNECT(path, isolation_level=None)
    try:
        db.execute("BEGIN IMMEDIATE")
        for pipe in peers:
            pipe.send((path, op, args, None))
        started = [receive(pipe) for pipe in peers]
        time.sleep(0.030)
        if until is not None:
            need(max(t for t, _ in started) < until)
            time.sleep(max(0, (until + 25 - watch.now()) / 1000))
        released = time.monotonic_ns()
        db.commit()
    finally:
        db.close()
    finished = [receive(pipe) for pipe in peers]
    overlap = released - max(t for _, t in started)
    need(overlap > 0 and min(t for _, t in finished) >= released)
    return [out for out, _ in finished], overlap // 1_000_000


def interrupt(path, fault, op, *args):
    with worker() as (process, pipe):
        pipe.send((path, op, args, fault))
        receive(pipe)
        value = receive(pipe)
        need(fault == "owner" or value == fault)
        process.kill()
        process.join(5)
        need(process.exitcode == -signal.SIGKILL)
    db = CONNECT(path, isolation_level=None)
    try:
        need(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)])
    finally:
        db.close()
    return value


def one_owner(rows):
    need(Counter(r["status"] for r in rows) == {"claimed": 1, "busy": N - 1})
    return next(r for r in rows if r["status"] == "claimed")


def contention(peers, path):
    base = seed(path)
    rows, first = race(peers, path, "claim", 8000)
    h = one_owner(rows)
    need(show.check(path, h) and h["message"] == watch.inbox(path))
    samples = stamps()
    results, second = race(peers, path, "finish", h, samples)
    stamp = expected(h, samples)
    need(results.count(stamp) == 1 and results.count(STALE) == N - 1)
    need(show.receipt(path, h["event"]) == stamp and watch.inbox(path) == EMPTY)
    need(watch.sync(path, sheet(base, [1, 2, 3, 4])) == {"status": "skip"})
    return [first, second], stamp["gap"]


def takeover(peers, path):
    seed(path)
    old = interrupt(path, "owner", "claim", 1600)
    need(old["status"] == "claimed" and show.check(path, old))
    attempts, a = race(peers, path, "claim")
    need(attempts == [{"status": "busy"}] * N)
    time.sleep(max(0, (old["lease_until"] + 25 - watch.now()) / 1000))
    rows, b = race(peers, path, "claim", 8000)
    h = one_owner(rows)
    need(old["event"] == h["event"] and old["owner"] != h["owner"])
    need(not show.check(path, old) and not show.release(path, old))
    samples = stamps()
    need(show.finish(path, old, samples) == STALE)
    need(show.finish(path, h, samples) == expected(h, samples))
    return [a, b]


def barriers(peers, home):
    paths = [home / key for key in ("replaced", "revoked", "expired")]
    base = [seed(p) for p in paths]
    handles = [show.claim(p, 8000 if i < 2 else 1450) for i, p in enumerate(paths)]
    samples = stamps()
    delays = []
    for i in (2, 0, 1):
        path, h = paths[i], handles[i]
        if i == 0:
            newer = confirm(path, base[i], 6)
        elif i == 1:
            watch.revoke(path)
        results, overlap = race(
            peers,
            path,
            "finish",
            h,
            samples,
            until=h["lease_until"] if i == 2 else None,
        )
        need(results == [STALE] * N)
        need(show.receipt(path, h["event"]) == EMPTY)
        delays.append(overlap)
        if i == 0:
            need(watch.inbox(path) == newer)
            need(show.claim(path)["event"] != h["event"])
        if i == 1:
            need(watch.inbox(path) == EMPTY and show.claim(path) == EMPTY)
        if i == 2:
            need(watch.inbox(path) == h["message"])
    return delays


def lost_replies(home):
    # Both calls are interrupted before the caller receives any finish result.
    a, b = home / "before", home / "after"
    for path in (a, b):
        seed(path)
    x, y = show.claim(a, 9000), show.claim(b, 9000)
    samples = stamps()
    interrupt(a, "before", "finish", x, samples)
    need(show.receipt(a, x["event"]) == EMPTY and watch.inbox(a) == x["message"])
    need(show.check(a, x) and show.finish(a, x, samples) == expected(x, samples))
    interrupt(b, "after", "finish", y, samples)
    need(
        show.receipt(b, y["event"]) == expected(y, samples) and watch.inbox(b) == EMPTY
    )
    need(show.finish(b, y, samples) == STALE)


def commit_window():
    """Follow-up. Delay a real write commit with an open SQLite read transaction."""
    rows = {}
    with TemporaryDirectory() as home, worker() as (_, pipe):
        for op in ("claim", "finish"):
            path = Path(home).resolve() / op
            seed(path)
            if op == "claim":
                show.install(path)
                args = (1200,)
            else:
                handle = show.claim(path, 1700)
                samples = stamps()
                args = (handle, samples)
            reader = CONNECT(path, isolation_level=None)
            try:
                need(reader.execute("PRAGMA journal_mode").fetchone() == ("delete",))
                reader.execute("BEGIN")
                reader.execute("SELECT * FROM watch").fetchall()
                pipe.send((path, op, args, "trace"))
                receive(pipe)
                marker, before = receive(pipe)
                need(marker == "write")
                if op == "claim":
                    time.sleep(1.25)
                else:
                    need(before < handle["lease_until"])
                    time.sleep(
                        max(0, (handle["lease_until"] + 50 - watch.now()) / 1000)
                    )
                need(not pipe.poll())
                unlocked = watch.now()
                reader.commit()
            finally:
                reader.close()
            result, _ = receive(pipe)
            after = watch.now()
            if op == "claim":
                handle = result
                need(handle["status"] == "claimed" and not show.check(path, handle))
                need(watch.inbox(path) == handle["message"])
            else:
                need(result == expected(handle, samples))
                need(
                    show.receipt(path, handle["event"]) == result
                    and watch.inbox(path) == EMPTY
                )
            until = handle["lease_until"]
            need(before < until <= unlocked <= after < handle["message"]["until"])
            rows[op] = {
                "status": result["status"],
                "commit_ms": before - until,
                "unlock_ms": unlocked - until,
                "response_ms": after - until,
            }
    return {
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "relative_to_lease_end": rows,
    }


def run():
    start = time.monotonic()
    with TemporaryDirectory() as tmp, pool() as peers:
        home = Path(tmp).resolve()
        delays, gaps = [], []
        for i in range(4):
            overlaps, gap = contention(peers, home / str(i))
            delays.extend(overlaps)
            gaps.append(gap)
        delays.extend(takeover(peers, home / "transfer"))
        delays.extend(barriers(peers, home))
        lost_replies(home)
    return {
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "workers": N,
        "rounds": len(gaps),
        "locked_calls": len(delays) * N,
        "min_overlap_ms": min(delays),
        "max_sample_gap_ms": max(gaps),
        "sigkill": 3,
        "duration_ms": round((time.monotonic() - start) * 1000),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit-window", action="store_true")
    data = commit_window() if parser.parse_args().commit_window else run()
    print(json.dumps(data, sort_keys=True))
