"""One controlled broker and independent receiver processes. No remote endpoint."""

import json
import select
import sqlite3
import subprocess
import sys
import time
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path

from tools.lantern_persist import PATHS, Inbox

CASES = (
    "normal",
    "offline",
    "before",
    "returned",
    "commit",
    "acked",
    "reset_before",
    "reset_returned",
    "source",
    "stale",
    "revoked",
    "quiet",
)
OFF = {"offline", "source", "stale", "revoked", "quiet"}


def millis():
    return time.time_ns() // 1000000


@contextmanager
def children(hub, folder, order, action):
    from .mqtt_lab import PREFIX, check

    def stop(p):
        if p.poll() is None:
            p.kill()
            p.wait(timeout=4)

    with ExitStack() as cleanup:
        jobs = {}
        for key in order:
            path = key.split("_")[-1]
            check(path in PATHS)
            p = jobs[key] = cleanup.enter_context(
                subprocess.Popen(
                    [sys.executable, "-B", "-m", "optional.lantern_persist_rx"],
                    stdout=subprocess.PIPE,
                    stdin=subprocess.PIPE,
                )
            )
            cleanup.callback(stop, p)
            args = {
                "action": action,
                "mode": path,
                "topic": PREFIX + "TEA",
                "file": str(Path(folder) / (key + ".db")),
                "name": key,
                "port": hub.port,
                "password": hub.credentials["reader"],
            }
            p.stdin.write((json.dumps(args) + "\n").encode())
            p.stdin.close()
        if action not in ("resume", "clean"):
            for p in jobs.values():
                check(
                    select.select([p.stdout], [], [], 10)[0]
                    and p.stdout.readline() == b"ready\n"
                )
        yield jobs


def collect(jobs, cut):
    out = {}
    for key, p in jobs.items():
        code = p.wait(timeout=15)
        if code != (70 if cut else 0):
            raise RuntimeError(f"Unexpected subscriber exit {key}: {code}")
        out[key] = dict(json.loads(p.stdout.read()), code=code)
    return out


def transport(kind, order, folder, change, probe):
    from .mqtt_lab import PREFIX, Link, broker

    offline = kind in OFF
    action = "offline" if offline else kind
    doc = {
        "start": millis(),
        "publish": None,
        "second": None,
        "restart": None,
        "revoked": None,
    }
    with broker() as hub, Link(hub, "seller", seller=True) as seller:
        with children(hub, folder, order, action) as jobs:
            if offline:
                doc["first"] = collect(jobs, False)
            doc["ready"] = millis()
            if kind != "quiet":
                change(0)
            if kind not in ("source", "quiet"):
                begin = millis()
                rc = seller.send(PREFIX + "TEA", b"1", False)
                doc["publish"] = {"start": begin, "finish": millis(), "rc": rc}
            if not offline:
                doc["first"] = collect(jobs, kind != "normal")
        doc["settled"] = millis()
        if kind != "quiet":
            probe()
        if kind == "stale":
            change(2)
            probe()
        if kind == "revoked":
            for key in order:
                with closing(sqlite3.connect(Path(folder) / (key + ".db"))) as db:
                    Inbox(db, key.split("_")[-1]).close()
            doc["revoked"] = millis()
        if kind != "normal":
            doc["restart"] = millis()
            stage = "clean" if kind.startswith("reset") else "resume"
            with children(hub, folder, order, stage) as jobs:
                doc["second"] = collect(jobs, False)
    doc["finish"] = millis()
    return doc
