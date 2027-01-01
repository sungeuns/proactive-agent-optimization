"""Isolated guest trials with fresh carts or per-request Woo shipping recalculation."""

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

from tools import sprint_kit
from tools.sale_times import require

from . import bell_live as b
from . import sprint_guard as guard

now, wait, lab, base, c = b.now, b.wait, b.lab, b.base, b.c
GROUPS = ("fresh", "reuse", "fresh5", "reuse5")
PEOPLE = {"one": 100000, "two": 100000, "three": 99999}
ARMS = tuple(g + "_" + k for g in GROUPS for k in PEOPLE)


def path(long, raw=False):
    return (
        b.ROOT
        / ("artifacts" if raw else "results")
        / (
            "sprint-"
            + ("long" if long else "early")
            + ("-latest" if raw else "")
            + ".json"
        )
    )


def versions():
    return b.versions() | {"sprint": base.digest(sprint_kit.package())}


def policy(arm, epoch):
    p = b.policy("amount", epoch)
    return p | {"item": [11, "LEAD-B", PEOPLE[arm.split("_")[1]]], "shipping": 2500}


def measure(long):
    steps = b.STEPS[1 if long else 2]
    for mod in (*b.KITS.values(), sprint_kit):
        require(mod.package() == mod.ZIP.read_bytes())
    x = lab.x
    x.PANEL["clock_exact"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,000원")
    x.PANEL["clock_wrong"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,001원")
    log = {
        "kits": versions(),
        "changes": [],
        "public": [],
        "status": {},
    }
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")))
        shop = stack.enter_context(guard.store())
        for phase in ("before", "sale", "shipping"):
            first = shop(phase)
        require(first["items"]["11"]["total"] == 100000)
        network = stack.enter_context(guard.server(folder, shop))
        screens = {a: stack.enter_context(x.desktop()) for a in ARMS}
        pool = stack.enter_context(ThreadPoolExecutor(24))
        list(pool.map(lambda s: s.calibrate(prefix="clock_"), screens.values()))
        log["calibration"] = [
            {v: k for k, v in s.templates.items()} for s in screens.values()
        ]

        def update(i):
            began = now()
            flag = shop(
                "higher" if i == 1 else "packing:on" if b.FEES[i] else "packing:off"
            )
            applied = now()
            actual = shop("cart:11")
            confirmed = now()
            require(flag["fee"] == actual["fee"] == b.FEES[i])
            log["changes"].append(
                {
                    "began": began,
                    "applied": applied,
                    "confirmed": confirmed,
                    "actual": actual,
                }
            )
            print(i, actual, confirmed, flush=True)

        update(0)
        epoch = log["origin"] = now() + 11000
        cfg = base.seller("change", epoch) | {"budget": 6, "ttl": 75}
        require(
            base.run(folder, "seller", "start", "--guest-cart", config=cfg)
            == [{"active": True}]
        )
        lanes = log["lanes"] = {arm: [] for arm in ARMS}
        log["policies"] = {arm: policy(arm, epoch) for arm in ARMS}
        for arm, p in log["policies"].items():
            home = folder / arm
            home.mkdir(mode=0o700)
            dest = home / "watch.json"
            dest.write_bytes(c.compact(p))
            dest.chmod(0o600)
        marks = [[] for _ in screens]

        def watch():
            wall, mono = now(), x.ms()
            while now() < epoch + b.LIMIT:
                lab.observe(list(screens.values()), marks, epoch)
                time.sleep(0.022)
            lab.check_drift(wall, mono)

        watcher = pool.submit(watch)

        def deliver(arm):
            group = arm.split("_")[0]
            delay = 5000 if group.endswith("5") else 0
            args = [
                sys.executable,
                "-I",
                "-B",
                sprint_kit.ZIP,
                "watch",
                folder / arm,
                "--guest-cart",
                "--twice",
                "--" + group.rstrip("5"),
                "--lab",
                *network,
            ]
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
                    for i in range(5):
                        if i:
                            if not ready[i].wait(timeout=70):
                                raise ValueError("missing publication")
                            pub = log["public"][i]
                            wait(pub["release"] + delay)
                            began = now()
                            proc.stdin.write(c.compact(pub["total"]) + b"\n")
                            proc.stdin.flush()
                        raw = proc.stdout.readline(4097)
                        received = now()
                        if not raw:
                            raise ValueError(arm, i, proc.stderr.read(150))
                        r = json.loads(raw)
                        require(raw == c.compact(r) + b"\n")
                        entry = {
                            "stage": i,
                            "start": began,
                            "received": received,
                            "reply": r,
                        }
                        if r["alerts"]:
                            (alert,) = r["alerts"]
                            require(
                                now() < alert["expires"]
                                and alert["sku"] == lab.PRODUCT[1]
                            )
                            x.PANEL["clock_" + arm] = (
                                "OfferWatch  /  " + alert["sku"],
                                f"배송비 포함  {alert['total']:,}원",
                            )
                            entry["sent"] = now()
                            screens[arm].send("clock_" + arm, timeout=650)
                            entry["accepted"] = now()
                        lanes[arm].append(entry)
                    proc.stdin.close()
                    log["status"][arm] = proc.wait(timeout=10)
                    require(not proc.stdout.read() and not proc.stderr.read())
                    require((folder / arm / "used").read_bytes() == b"")
                finally:
                    if proc.poll() is None:
                        proc.kill()

        ready = [Event() for _ in steps]
        tasks = [pool.submit(deliver, arm) for arm in ARMS]
        for i, t in enumerate(steps):
            wait(epoch + (t * 1000 if i else -4000))
            if i:
                update(i)
            (sample,) = base.run(folder, "seller", "tick", "--lab", *network)
            notice = b.call(folder, "seller", "publish", "--omit-total")
            total = b.call(folder, "seller", "publish")
            require(total == notice | {"total": 100000 + b.FEES[i]})
            log["public"].append(
                {"sample": sample, "notice": notice, "total": total, "release": now()}
            )
            ready[i].set()
            if i:
                for task in tasks:
                    if task.done():
                        task.result()
        for task in tasks:
            task.result(timeout=20)
        watcher.result(timeout=85)
        log["screens"] = [lab.encode(v) for v in marks]
        require(base.run(folder, "seller", "stop") == [{"stopped": True}])
    log["orders"] = 0
    path(long, True).write_bytes(c.compact(log) + b"\n")
    return log


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--long", action="store_true")
    cli.add_argument("--measure", action="store_true")
    args = cli.parse_args()
    if args.measure:
        for arm, lane in measure(args.long)["lanes"].items():
            print(
                arm, [x["reply"]["state"] for x in lane], sum("sent" in x for x in lane)
            )
    else:
        print(path(args.long))
