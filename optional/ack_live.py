"""Measure public storage acknowledgements separately from Bell and screen outcomes."""

import argparse
import json
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

from tools import ack_kit
from tools.sale_times import require

from . import bell_live as b

now, wait, lab, base, c = b.now, b.wait, b.lab, b.base, b.c
ARMS = (
    "once",
    "blind",
    "clean",
    "once_loss",
    "blind_loss",
    "retry",
    "reply",
    "stalled",
    "resume",
    "outage",
    "notice",
    "two",
)
DIRECT = {"once", "once_loss", "blind", "blind_loss"}
GAPS = {"once_loss", "blind_loss", "retry", "notice"}


def path(long, raw=False):
    return (
        b.ROOT
        / ("artifacts" if raw else "results")
        / (
            "ack-"
            + ("long" if long else "early")
            + ("-latest" if raw else "")
            + ".json"
        )
    )


def versions():
    return b.versions() | {"ack": base.digest(ack_kit.package())}


def invoke(folder, arm, action, *args, data=None):
    name = arm + ("-inbox" if action in ("read", "store") else "-sender")
    if args:
        name = arm + "-" + args[0].removeprefix("--")
    out = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            ack_kit.ZIP,
            action,
            folder / name,
            *(() if action == "stop" else args),
        ],
        cwd=folder,
        capture_output=True,
        check=False,
        input=c.compact(data) + b"\n" if data is not None else b"",
        timeout=12,
    )
    if out.returncode:
        raise ValueError(arm, action, out.stderr[-300:])
    if out.stdout:
        value = json.loads(out.stdout)
        require(out.stdout == c.compact(value) + b"\n")
        return value
    return None


def measure(long):
    steps = b.STEPS[1 if long else 2]
    for mod in (*b.KITS.values(), ack_kit):
        require(mod.package() == mod.ZIP.read_bytes())
    x = lab.x
    x.PANEL["clock_exact"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,000원")
    x.PANEL["clock_wrong"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,001원")
    log = {
        "kits": versions(),
        "changes": [],
        "public": [],
        "pages": [],
        "starts": {},
        "stops": {},
    }
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")))
        shop = stack.enter_context(b.store())
        for phase in ("before", "sale", "shipping"):
            first = shop(phase)
        require(first["items"]["11"]["total"] == 100000)
        _, network = stack.enter_context(lab.server(folder, shop))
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
        epoch = log["origin"] = now() + 9000
        cfg = base.seller("change", epoch) | {"budget": 6, "ttl": 75}
        require(
            base.run(folder, "seller", "start", "--guest-cart", config=cfg)
            == [{"active": True}]
        )
        lanes = log["lanes"] = {a: {"status": 0, "ticks": [], "wire": []} for a in ARMS}
        locks = {a: threading.Lock() for a in ARMS}
        p = b.policy("amount", epoch)
        log["settings"] = {
            "origin": p["origin"],
            "product": p["item"][:2],
            "interval": 2,
            "attempts": 3,
            "until": p["until"],
        }

        def start(a):
            if a not in DIRECT:
                for role in ("sender", "inbox"):
                    require(
                        invoke(folder, a, "start", "--" + role, data=log["settings"])
                        == {"active": role}
                    )
            return b.call(folder, a, "start", "--guest-cart", "--twice", data=p)

        log["starts"] = dict(zip(ARMS, pool.map(start, ARMS), strict=True))
        marks = [[] for _ in screens]

        def watch():
            wall, mono = now(), x.ms()
            while now() < epoch + b.LIMIT:
                lab.observe(list(screens.values()), marks, epoch)
                time.sleep(0.022)
            lab.check_drift(wall, mono)

        watcher = pool.submit(watch)

        def agent(a, i, due, msg):
            wait(due)
            start = now()
            op = "hear" if i else "visit"
            reply = b.call(folder, a, op, "--lab", *network, data=msg)
            entry = {
                "action": op,
                "stage": i,
                "due": due,
                "message": msg,
                "start": start,
                "reply": reply,
                "received": now(),
            }
            if reply["alerts"]:
                (alert,) = reply["alerts"]
                require(now() < alert["expires"] and alert["sku"] == lab.PRODUCT[1])
                x.PANEL["clock_" + a] = (
                    "OfferWatch  /  " + alert["sku"],
                    f"배송비 포함  {alert['total']:,}원",
                )
                entry["sent"] = now()
                screens[a].send("clock_" + a, timeout=650)
                entry["accepted"] = now()
            lanes[a]["ticks"].append(entry)

        def deliver(a, i):
            with locks[a]:
                event = log["public"][i]
                msg = event["notice" if a == "notice" else "total"]
                if a not in DIRECT:
                    require(invoke(folder, a, "queue", data=msg) is None)
                due = event["release"]
                for n in range(1 if a.startswith("once") else 3):
                    wait(due)
                    pkt = msg if a in DIRECT else invoke(folder, a, "next")
                    require(pkt)
                    sent = now()
                    due = sent + 2000
                    row = {"stage": i, "packet": pkt, "sent": sent}
                    lanes[a]["wire"].append(row)
                    if (
                        (a in GAPS and i in (2, 3) and n == 0)
                        or (a == "two" and i in (2, 3) and n < 2)
                        or (a == "outage" and i == 3)
                    ):
                        continue
                    if a in DIRECT:
                        row["pull"] = sent
                        agent(a, i, sent, msg)
                        continue
                    row["receipt"] = invoke(folder, a, "store", data=pkt)
                    row["stored"] = now()
                    if not (a == "reply" and i == 2 and n == 0):
                        require(invoke(folder, a, "ack", data=row["receipt"]) is None)
                        row["settled"] = now()
                    if a == "stalled" and i == 3:
                        break
                    if a == "resume" and i == 3:
                        wait(row["settled"] + 3000)
                    row["pull"] = now()
                    read = invoke(folder, a, "read")
                    require(read == msg)
                    agent(a, i, row["pull"], read)
                    if "settled" in row:
                        break

        tasks = [pool.submit(agent, a, 0, epoch, None) for a in ARMS]
        for i, t in enumerate(steps):
            wait(epoch + (t * 1000 if i else -4000))
            if i:
                update(i)
            (row,) = base.run(folder, "seller", "tick", "--lab", *network)
            notice = b.call(folder, "seller", "publish", "--omit-total")
            total = b.call(folder, "seller", "publish")
            release = now()
            require(total == notice | {"total": 100000 + b.FEES[i]})
            log["public"].append(
                {"sample": row, "notice": notice, "total": total, "release": release}
            )
            if i:
                tasks.extend(pool.submit(deliver, a, i) for a in ARMS)
        for task in tasks:
            task.result(timeout=45)
        watcher.result(timeout=90)
        log["screens"] = [lab.encode(v) for v in marks]

        def stop(a):
            if a not in DIRECT:
                require(invoke(folder, a, "next") is None)
                for role in ("sender", "inbox"):
                    require(invoke(folder, a, "stop", "--" + role) == {"stopped": True})
            return b.call(folder, a, "stop")

        log["stops"] = dict(zip(ARMS, pool.map(stop, ARMS), strict=True))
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
                arm,
                len(lane["wire"]),
                [x["reply"]["state"] for x in lane["ticks"]],
                sum("sent" in x for x in lane["ticks"]),
            )
    else:
        print(path(args.long))
