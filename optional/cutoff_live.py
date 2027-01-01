"""Compare isolated live desktop alerts for identical WooCommerce sales."""

import argparse
import json
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from threading import Event

from tools import cutoff as k
from tools import cutoff_kit as kit
from tools.cutoff_screen import Owner
from tools.sale_times import require

from . import cutoff_store as shop

b = shop.b
c, lab, now, wait = b.c, b.lab, b.now, b.wait
MODES = {"plain": "plain", "time": "time", "html": "key", "json": "key", "cart": "cart"}
ARMS = tuple(f"{g}_{p}" for g in MODES for p in ("once", "twice")) + (
    "json_quiet",
    "plain_held",
    "json_held",
)
CASES = ("late", "early", "extension")


def path(case, raw=False):
    require(case in CASES)
    return (
        b.ROOT
        / ("artifacts" if raw else "results")
        / ("cutoff-" + case + ("-latest" if raw else "") + ".json")
    )


def sequence(case):
    # Time of change, sale start and promised end, send offset, kind.
    ext = case == "extension"
    plan = [(6, 6, 15, 12700 if case == "late" else 7300, "open")]
    if ext:
        plan.append((11, 6, 25, 17300, "extend"))
    plan.extend(
        [
            (25 if ext else 15, None, None, None, "gap"),
            (
                31 if ext else 21,
                31 if ext else 21,
                42 if ext else 32,
                32300 if ext else 22300,
                "new",
            ),
        ]
    )
    if case == "early":
        plan.append((24, None, None, None, "old_cancel"))
    plan.append(
        (42 if ext else 26 if case == "early" else 32, None, None, None, "stop")
    )
    return plan


def policy(arm, epoch):
    return {
        "origin": c.LAB,
        "item": [11, "LEAD-B", 99999 if arm.endswith("quiet") else 100000],
        "shipping": 2500,
        "until": epoch // 1000 + 90,
        "interval": 1,
        "budget": 4,
    }


def encode(msg, arm):
    group = arm.split("_")[0]
    return k.line(k.project(msg, MODES[group]), group in ("plain", "time", "html"))


def trial(case):
    require(kit.package() == kit.ZIP.read_bytes())
    x = lab.x
    x.PANEL["clock_exact"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,000원")
    x.PANEL["clock_wrong"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,001원")
    trace = {
        "kit": b.base.digest(kit.package()),
        "case": case,
        "steps": [],
        "lanes": {},
    }
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")))
        store, change = stack.enter_context(shop.store())
        change()
        trace["base"] = store("cart:11")
        require(trace["base"]["total"] == 113500)
        network = stack.enter_context(shop.guard.server(folder, store))
        screens = {arm: stack.enter_context(x.desktop()) for arm in ARMS}
        pool = stack.enter_context(ThreadPoolExecutor(len(screens) + 3))
        list(pool.map(lambda s: s.calibrate(prefix="clock_"), screens.values()))
        trace["calibration"] = [
            {v: k for k, v in screen.templates.items()} for screen in screens.values()
        ]
        marks = [[] for _ in ARMS]
        epoch = trace["epoch"] = (now() // 1000 + 4) * 1000
        steps = sequence(case)
        limit = trace["limit"] = steps[-1][0] * 1000 + 3300
        owners = {}
        for arm, screen in screens.items():
            if arm.endswith("_held"):
                screen.pause(True)
            home = folder / arm
            home.mkdir(mode=0o700)
            p = home / "watch.json"
            p.write_bytes(c.compact(policy(arm, epoch)))
            p.chmod(0o600)
            lane = trace["lanes"][arm] = {"decisions": [], "sent": [], "close": []}

            def send(alert, duration, screen=screen, lane=lane):
                require(alert["sku"] == "LEAD-B" and alert["total"] == 100000)
                at = now()
                ident = screen.send("clock_exact", timeout=duration)
                lane["sent"].append([alert["number"], at, now(), ident, duration])
                return ident

            def close(ident, screen=screen, lane=lane):
                at = now()
                screen.close(ident)
                lane["close"].append([ident, at, now()])

            owners[arm] = Owner(send, close)

        done = Event()
        triggers = [Event() for _ in steps]

        def observe():
            wall, mono = now(), x.ms()
            while now() < epoch + limit and not done.is_set():
                lab.observe(list(screens.values()), marks, epoch)
                time.sleep(0.019)
            lab.check_drift(wall, mono)

        def timers():
            resumed = False
            while now() < epoch + limit and not done.is_set():
                for owner in owners.values():
                    owner.poll()
                if not resumed and now() >= epoch + 16000:
                    for arm, screen in screens.items():
                        if arm.endswith("_held"):
                            screen.pause(False)
                            trace["lanes"][arm]["resumed"] = now()
                    resumed = True
                time.sleep(0.009)

        def work(arm):
            group = arm.split("_")[0]
            args = [
                sys.executable,
                "-I",
                "-B",
                kit.ZIP,
                "watch",
                folder / arm,
                "--guest-cart",
                "--mode",
                MODES[group],
                "--lab",
                *network,
            ]
            if arm.endswith("_twice"):
                args.append("--twice")
            if group in ("plain", "time", "html"):
                args.append("--html")
            lane = trace["lanes"][arm]
            wait(epoch)
            began = now()
            with subprocess.Popen(
                args,
                cwd=folder,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            ) as proc:
                try:
                    for idx in range(-1, len(steps)):
                        size = 0
                        if idx >= 0:
                            require(triggers[idx].wait(50))
                            if done.is_set():
                                return
                            event = trace["steps"][idx]
                            if "message" not in event:
                                continue
                            wait(event["due"])
                            wire = encode(event["message"], arm)
                            size = len(wire)
                            began = now()
                            proc.stdin.write(wire)
                            proc.stdin.flush()
                        raw = proc.stdout.readline(4097)
                        received = now()
                        if not raw:
                            raise ValueError(arm, idx, proc.stderr.read(180))
                        answer = json.loads(raw)
                        require(raw == c.compact(answer) + b"\n")
                        sent = owners[arm].deliver(answer)
                        lane["decisions"].append(
                            {
                                "index": idx,
                                "start": began,
                                "received": received,
                                "bytes": size,
                                "sent": sent,
                                "reply": answer,
                            }
                        )
                    proc.stdin.close()
                    lane["status"] = proc.wait(timeout=10)
                    require(not proc.stdout.read() and not proc.stderr.read())
                finally:
                    if proc.poll() is None:
                        proc.kill()
                    owners[arm].stop()

        watching = pool.submit(observe)
        clock = pool.submit(timers)
        tasks = [pool.submit(work, arm) for arm in ARMS]
        ids = []
        try:
            for idx, (sec, start, end, send_at, kind) in enumerate(steps):
                wait(epoch + sec * 1000)
                for task in (*tasks, clock, watching):
                    if task.done():
                        task.result()
                rec = {"kind": kind, "began": now()}
                if kind != "old_cancel":
                    details = (
                        change(epoch // 1000 + start, epoch // 1000 + end)
                        if start
                        else change()
                    )
                    rec.update(details)
                    rec["applied"] = now()
                    rec["actual"] = store("cart:11")
                    rec["confirmed"] = now()
                    if kind in ("open", "new"):
                        ids.append(rec["instance"])
                if kind != "gap":
                    instant = now()
                    msg = {
                        "origin": c.LAB,
                        "product": [11, "LEAD-B"],
                        "ready": instant,
                        "expires": instant + 60000,
                    }
                    if kind in ("stop", "old_cancel"):
                        msg.update(
                            cancel=True, instance=ids[0 if kind == "old_cancel" else 1]
                        )
                    else:
                        msg.update({v: rec[v] for v in k.EXTRA})
                        msg["total"] = rec["actual"]["total"]
                    rec.update(message=msg, due=epoch + send_at if send_at else instant)
                    require(instant <= rec["due"])
                trace["steps"].append(rec)
                print(case, kind, rec["began"] - epoch, now() - epoch, flush=True)
                triggers[idx].set()
            for task in tasks:
                task.result(timeout=20)
            clock.result(timeout=15)
            watching.result(timeout=15)
        finally:
            done.set()
            for e in triggers:
                e.set()
        trace["screens"] = [lab.encode(v) for v in marks]
    trace["orders"] = 0
    path(case, True).write_bytes(c.compact(trace) + b"\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", choices=CASES, required=True)
    trial(cli.parse_args().measure)
