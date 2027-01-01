"""Count actual local SQLite opens in separate price watchers with a shared schedule."""

import hashlib
import json
import os
import runpy
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

from tools import offerwatch_renew_reopen_watch as host
from tools import offerwatch_renew_sentry_app as seller

from . import catch_renew_sentry_app as build
from .catch_renew_show_live import OUT, private

app, w, need = host.app, host.w, host.need
wait_for_offer = runpy.run_path("/lab/examples/renew-reopen/wait_for_offer.py")[
    "wait_for_offer"
]
KEY = ["PocketLab", "CL-101", "63122"]
MODES = ("demo", "paced", "wait", "wake")
SCENES = ("quiet", "same", "higher", "revoke", "miss", "race")
wait_changed = runpy.run_path("/lab/examples/renew-reopen/wait_changed.py")[
    "wait_changed"
]
counter = threading.local()


def count(_):
    counter.sql += 1


def note(event, args):
    if event == "sqlite3.connect" and getattr(counter, "active", False):
        counter.opens += 1


connect = w.sqlite3.connect


def observed(*args, **kwargs):
    db = connect(*args, **kwargs)
    if getattr(counter, "active", False):
        db.set_trace_callback(count)
    return db


def sleep(t):
    time.sleep(max(0, t - w.now()) / 1000)


def worker(mode, path, source, wake, cut):
    job = host.Listen(path, source)
    sleep(cut)
    begin = w.now()
    counter.opens = counter.sql = 0
    counter.active = True
    cpu = time.thread_time_ns()
    try:
        if mode in ("wait", "wake"):
            result = (
                wait_for_offer(job, wake) if mode == "wait" else wait_changed(job, wake)
            )
        else:
            while (result := job.poll()) is None:
                time.sleep(0.015 if mode == "demo" else 0.1)
    finally:
        duration = time.thread_time_ns() - cpu
        counter.active = False
    return {
        "begin": begin,
        "end": w.now(),
        "cpu": duration,
        "sql": counter.sql,
        "opens": counter.opens,
        "status": result["status"],
        "reads": source.reads,
        "updates": source.notifications,
    }


def trial(home, exe, k, scene):
    home = home / str(k)
    home.mkdir(mode=0o700)
    with ExitStack() as stack:
        group = {}
        for i in range(4):
            mode = MODES[(k + i) % 4]
            path = home / f"{mode}.db"
            file = home / f"{mode}.csv"
            pipes = os.pipe()
            for fd in pipes:
                stack.callback(os.close, fd)
            group[mode] = (path, file, pipes)
        t = w.now()
        rows = [
            [i, t - 4000 + 1000 * i, unit, 4000, True, t + 20000]
            for i, unit in enumerate([95000, 100000, 96000], 1)
        ]
        cut = t + 930
        rows[2][-1] = cut
        d = {"scene": scene, "cut": cut, "rows": rows, "events": {}, "results": {}}
        jobs = {}
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=4))
        for mode, (path, file, pipes) in group.items():
            w.start(path, app.r.csv(KEY, rows[:1]), 100000, True)
            seller.publish(file, KEY, rows[-1])
            need(app.defer(path, app.page(KEY, rows, "marked"))["status"] == "wait")
            src = stack.enter_context(host.Source(exe, file))
            jobs[mode] = pool.submit(worker, mode, path, src, pipes[0], cut)
        need(w.now() < cut)
        if scene != "quiet":
            revoke = scene in ("revoke", "miss", "race")
            sleep(cut + (1050 if revoke else 1200))
            for mode, (path, file, pipes) in group.items():
                event = d["events"][mode] = {}
                if revoke:
                    w.revoke(path)
                    event["revoked"] = w.now()
                    if mode in ("wake", "wait") and scene != "miss":
                        os.write(pipes[1], b".")
                        event["wake"] = w.now()
                if not revoke or scene == "race":
                    row = [
                        4,
                        w.now(),
                        96000,
                        4000 + (scene == "higher"),
                        True,
                        cut + 5000,
                    ]
                    seller.publish(file, KEY, row)
                    event["row"] = row
                    event["at"] = w.now()
        for mode, job in jobs.items():
            outcome = job.result(timeout=7)
            outcome["inbox"] = w.inbox(group[mode][0])["status"]
            d["results"][mode] = outcome
        print(
            scene,
            [
                (m, x["status"], x["opens"], x["end"] - cut)
                for m, x in d["results"].items()
            ],
            flush=True,
        )
        return d


def main():
    private()
    sys.addaudithook(note)
    w.sqlite3.connect = observed
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        exe = home / build.APP.name
        exe.write_bytes(build.package())
        cases = []
        for k, scene in enumerate(SCENES + SCENES[::-1]):
            c = trial(home, exe, k, scene)
            cases.append(c)
            (OUT / f"{k}.json").write_text(json.dumps(c))
        (OUT / "trial.json").write_text(
            json.dumps(
                {"app": hashlib.sha256(exe.read_bytes()).hexdigest(), "cases": cases}
            )
        )
        print("OK", flush=True)


if __name__ == "__main__":
    main()
