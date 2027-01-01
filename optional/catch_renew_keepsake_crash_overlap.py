"""Overlap two actual SQLite writers and a reader at controlled transaction boundaries."""

import json
import os
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_keepsake as keeper

from . import catch_renew_keepsake_crash_cases as design
from . import catch_renew_keepsake_crash_live as lab
from .catch_renew_keepsake_crash_cases import check, digest, feed

OUT = design.OUT.with_name(design.STEM + "-overlap.json")
PLAN = design.ROOT / "research" / (design.STEM + "-overlap-plan.ko.md")


def sources():
    return {
        "plan": digest(PLAN.read_bytes()),
        "overlap": digest(Path(__file__).read_bytes()),
        "base": digest(design.OUT.read_bytes()),
        **design.sources(),
    }


def matrix():
    return product(
        design.STORES, design.JOURNALS, (3, 5), ("commit", "abort"), ("same", "changed")
    )


def conflict(current):
    shop, zone, rev, items = feed.u.catalog(current[0])
    if rev == 3:
        items["OW-C"][4] = 0
    else:
        check(rev == 5, "revision")
        items["OW-F"][2] = 0
    return (feed.u.render((shop, zone, rev, items)), *current[1:])


class AbortWrite(Exception):
    pass


def run_case(condition, inputs, reference):
    _, journal, rev, action, content = condition
    current = inputs[rev - 1]
    alternate = conflict(current) if content == "changed" else current
    canonical = reference[rev - 1]["head"].encode()
    written = threading.Event()
    blocked = threading.Event()
    release = threading.Event()
    original = keeper.connect
    events = {}

    def mark(event):
        events[event] = time.monotonic_ns()

    def hook(stage):
        mark(stage)
        if stage == "written":
            written.set()
            check(release.wait(5), "reader stalled")
            if action == "abort":
                mark("abort")
                raise AbortWrite

    def trace(statement):
        if statement == "BEGIN IMMEDIATE":
            mark("contending")
            blocked.set()

    def connect(path, mode):
        conn = original(path, mode)
        if threading.current_thread().name.startswith("rival"):
            conn.set_trace_callback(trace)
        return conn

    with tempfile.TemporaryDirectory(dir="/tmp", prefix=lab.TEMP) as tmp:
        db = Path(tmp) / "state.sqlite"
        lab.setup(db, journal)
        prior = lab.advance(db, inputs, rev - 1)
        with (
            patch.object(keeper, "connect", connect),
            ThreadPoolExecutor(max_workers=1, thread_name_prefix="owner") as owner,
            ThreadPoolExecutor(max_workers=1, thread_name_prefix="rival") as rival,
        ):
            first = owner.submit(keeper.advance, db, current[0], prior, hook=hook)
            try:
                check(written.wait(2), "first writer")
                second = rival.submit(
                    keeper.advance,
                    db,
                    alternate[0],
                    prior,
                    hook=lambda s: mark("second-" + s),
                )
                check(blocked.wait(2), "second writer")
                previous = digest(keeper.restore(db, prior, *inputs[rev - 2]))
                mark("read")
                try:
                    keeper.restore(db, canonical, *current)
                    new_visible = True
                except ValueError:
                    new_visible = False
                check(not first.done() and not second.done(), "writers should overlap")
            finally:
                mark("release")
                release.set()
            try:
                one = first.result().decode()
            except AbortWrite:
                one = "abort"
            try:
                two = second.result().decode()
            except ValueError:
                two = "rejected"
            mark("done")
        head, _ = lab.body(db)
        published = current if head == canonical else alternate
        result = keeper.restore(db, head, *published)
        try:
            keeper.restore(db, canonical, *current)
            exact = True
        except ValueError:
            exact = False
        return {
            "condition": condition,
            "events": events,
            "old": previous,
            "newVisible": new_visible,
            "first": one,
            "second": two,
            "restored": digest(result),
            "matches": exact,
        }


def capture():
    if OUT.exists():
        raise FileExistsError(OUT)
    before = sources()
    base = json.loads(design.OUT.read_bytes())
    records = {row["mode"]: row["reference"] for row in base["runs"]}
    inputs = {mode: design.store(mode)[0] for mode in design.STORES}
    rows = [run_case(c, inputs[c[0]], records[c[0]]) for c in matrix()]
    check(before == sources(), "changed inputs")
    with OUT.open("x") as f:
        json.dump(
            {"sources": before, "pid": os.getpid(), "rows": rows},
            f,
            separators=(",", ":"),
        )
    print(digest(OUT.read_bytes()))


if __name__ == "__main__":
    import sys

    if sys.argv[1:] != ["--run"]:
        raise SystemExit("Use --run")
    capture()
