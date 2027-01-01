"""Exploratory follow-up. Change only the time the user device hears of early cancellation."""

import argparse
import hashlib
import itertools
import json
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from threading import Event

from tools import cutoff as k
from tools.cutoff_screen import Owner
from tools.sale_times import require

from . import cutoff_live as t
from .cutoff_check import HIGH, LOW
from .woo.screen import decode

ROOT = t.b.ROOT
REPORT = ROOT / "results/cutoff-close.json"
MODES = ("advance", "saved", "confirmed", "delay", "lost")
now = t.now


def record(store, change, lab, pool, screens, phase, lag=None):
    watchers = {}
    rows = {}
    owners = {}
    active = Event()

    def consent():
        require(not active.is_set())

    def setup(mode):
        agent = k.Watch(t.policy("json_once", now()), "key", False, lab)
        watchers[mode] = agent
        reply = agent.tick(None, consent)
        require(reply["values"] == [111000, 2500, 0, 113500])
        return reply["traffic"]

    order = MODES[phase:] + MODES[:phase]
    for mode, screen in zip(order, screens, strict=True):
        require(screen.state() == "blank")
        row = rows[mode] = {}

        def send(alert, duration, screen=screen, row=row):
            require(alert["sku"] == "LEAD-B" and alert["total"] == 100000)
            row["sent"] = now()
            return screen.send("clock_exact", timeout=duration)

        def close(ident, screen=screen, row=row):
            screen.close(ident)
            row["closed"] = now()

        owners[mode] = Owner(send, close)
    for mode, log in zip(order, pool.map(setup, order), strict=True):
        rows[mode]["initial"] = log
    epoch = now()
    marks = [[] for _ in order]

    def observe():
        wall, mono = now(), t.lab.x.ms()
        while not active.is_set():
            t.lab.observe(screens, marks, epoch)
            time.sleep(0.013)
        t.lab.check_drift(wall, mono)

    def timers():
        while not active.is_set():
            for owner in owners.values():
                owner.poll()
            time.sleep(0.008)

    observer = pool.submit(observe)
    timer = pool.submit(timers)
    rec = {"epoch": epoch, "lanes": rows}
    try:
        start = epoch // 1000
        meta = change(start, start + 23)
        rec["actual"] = store("cart:11")
        require(rec["actual"] == LOW)
        ready = now()
        msg = rec["message"] = {
            "origin": t.c.LAB,
            "product": [11, "LEAD-B"],
            "total": 100000,
            "ready": ready,
            "expires": ready + 60000,
            **meta,
        }

        def show(mode):
            response = watchers[mode].tick(msg, consent)
            rows[mode]["reply"] = response
            require(owners[mode].deliver(response))

        list(pool.map(show, order))

        def remove(mode):
            stamp = rows[mode]["revoke"] = now()
            msg = {
                "origin": t.c.LAB,
                "product": [11, "LEAD-B"],
                "ready": stamp,
                "expires": stamp + 60000,
                "instance": meta["instance"],
                "cancel": True,
            }
            answer = watchers[mode].tick(msg, consent)
            require(answer["hide"] == [1] and not answer["traffic"])
            owners[mode].deliver(answer)

        due = rec["due"] = now() + 4500
        t.wait(due - 500)
        remove("advance")
        t.wait(due)
        rec["begin"] = now()
        change()
        rec["saved"] = now()
        if lag is None:
            remove("saved")
        else:

            def dispatch():
                t.wait(rec["saved"] + lag)
                remove("saved")

            task = pool.submit(dispatch)
        rec["check_started"] = now()
        rec["after"] = store("cart:11")
        rec["confirmed"] = now()
        if lag is not None:
            t.wait(rec["confirmed"] + lag)
        remove("confirmed")
        if lag is not None:
            task.result(timeout=2)
        t.wait(rec["confirmed"] + 1500)
        remove("delay")
        t.wait(due + 5000)
    finally:
        active.set()
        timer.result(timeout=5)
        observer.result(timeout=5)
        for owner in owners.values():
            owner.stop()
    for name, series in zip(order, marks, strict=True):
        rows[name]["frames"] = t.lab.encode(series)
    return rec


def measure(lag=None):
    x = t.lab.x
    x.PANEL["clock_exact"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,000원")
    x.PANEL["clock_wrong"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,001원")
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")))
        store, change = stack.enter_context(t.shop.store())
        change()
        port, ca = stack.enter_context(t.shop.guard.server(folder, store))
        screens = [stack.enter_context(x.desktop()) for _ in MODES]
        pool = stack.enter_context(ThreadPoolExecutor(9))
        list(pool.map(lambda screen: screen.calibrate(prefix="clock_"), screens))
        calibration = [
            {v: k for k, v in screen.templates.items()} for screen in screens
        ]
        rows = []
        for i in range(len(MODES)):
            rows.append(record(store, change, (int(port), ca), pool, screens, i, lag))
            print(i, flush=True)
    return {
        "kit": t.b.base.digest(t.kit.package()),
        "calibration": calibration,
        "rows": rows,
        "orders": 0,
        **({} if lag is None else {"lag": lag}),
    }


def grade(data, lag=None):
    require(data.get("lag") == lag and lag in (None, 0, 100))
    require(data["kit"] == t.b.base.digest(t.kit.package()) and data["orders"] == 0)
    require(len(data["rows"]) == len(data["calibration"]) == len(MODES))
    for template in data["calibration"]:
        require(
            set(template) == {"exact", "wrong", "blank"}
            and len(set(template.values())) == 3
        )
        require(
            all(
                len(bytes.fromhex(x)) == hashlib.sha256().digest_size
                for x in template.values()
            )
        )
    summary = {mode: [] for mode in MODES}
    ids = set()
    for i, rec in enumerate(data["rows"]):
        require(rec["actual"] == LOW and rec["after"] == HIGH)
        lanes = rec["lanes"]
        require(tuple(lanes) == MODES[i:] + MODES[:i])
        epoch, due, start, saved, checked = (
            rec[k] for k in ("epoch", "due", "begin", "saved", "confirmed")
        )
        require(due <= start < saved < checked < due + 1500)
        if lag is not None:
            require(saved <= rec["check_started"] < min(checked, saved + 50))
            require(lanes["saved"]["revoke"] < checked)
        msg = rec["message"]
        require(msg["start"] == epoch // 1000 and msg["end"] == msg["start"] + 23)
        k.validate(msg, t.policy("json_once", epoch), "key", msg["ready"])
        require(msg["instance"] not in ids)
        ids.add(msg["instance"])
        for mode, lane in lanes.items():
            require(
                [x[2] for x in lane["initial"]] == [200, 200, 201]
                and lane["initial"][-1][1] <= epoch
            )
            r = lane["reply"]
            require(
                r["window"] == {key: msg[key] for key in k.EXTRA}
                and r["values"] == [97500, 2500, 0, 100000]
            )
            (alert,) = r["alerts"]
            require(
                msg["ready"]
                <= r["at"]
                <= r["traffic"][0][0]
                <= r["traffic"][0][1]
                <= alert["checked"]
                <= lane["sent"]
                <= due - 4400
            )
            if mode == "lost":
                require(
                    "revoke" not in lane
                    and abs(lane["closed"] - alert["hide_by"]) < 100
                )
            else:
                target = {
                    "advance": due - 500,
                    "saved": saved + (lag or 0),
                    "confirmed": checked + (lag or 0),
                    "delay": checked + 1500,
                }[mode]
                require(target <= lane["revoke"] <= lane["closed"] <= target + 100)
            frames = decode(lane["frames"])
            gaps = [b[0] - a[0] for a, b in itertools.pairwise(frames)]
            require(
                min(gaps) > 0
                and max(gaps) <= 100
                and frames[0][1] == frames[-1][1] == "blank"
            )
            require(frames[-1][0] + epoch > due + 4750)
            require(all(s in ("blank", "exact") for _, s in frames))
            hits = [ms + epoch for ms, s in frames if s == "exact"]
            first, last = hits[0], hits[-1]
            require(
                not any(first < ms + epoch < last and s == "blank" for ms, s in frames)
            )
            require(
                lane["sent"] <= first <= start - 3000 and last <= lane["closed"] + 100
            )
            summary[mode].append(
                {
                    "blank": next(
                        ms + epoch
                        for ms, s in frames
                        if ms + epoch > last and s == "blank"
                    )
                    - saved,
                    "vs_begin": last - start,
                    "vs_saved": last - saved,
                    "vs_confirmed": last - checked,
                    "gap": max(gaps),
                    "visible": last - first,
                }
            )
    return summary


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    cli.add_argument("--parallel", type=int, choices=[0, 100])
    args = cli.parse_args()
    path = (
        REPORT
        if args.parallel is None
        else REPORT.with_name("cutoff-parallel-" + str(args.parallel) + ".json")
    )
    if args.measure:
        data = measure(args.parallel)
        (ROOT / "artifacts" / (path.stem + "-latest.json")).write_bytes(
            t.c.compact(data) + b"\n"
        )
        grade(data, args.parallel)
        path.write_bytes(t.c.compact(data) + b"\n")
    for mode, rows in grade(json.loads(path.read_bytes()), args.parallel).items():
        print(mode, [(r["vs_saved"], r["blank"]) for r in rows])
