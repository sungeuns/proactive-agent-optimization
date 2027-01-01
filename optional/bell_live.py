"""Separate WooCommerce stores, paired public notices and isolated foreground desktops."""

import argparse
import json
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import bell_kit, clock_kit, counter_kit
from tools.sale_times import require

from . import counter_live as base
from . import lead_woo as native

c, lab, wait, now = base.c, base.lab, base.wait, base.now
ROOT = base.ROOT
ARMS = (
    "visit7",
    "visit30",
    "page7",
    "page30",
    "notice",
    "amount",
    "extra",
    "late",
    "lost",
    "retry30",
    "retry60",
)
TIMED = {"visit7": 7, "visit30": 30, "page7": 7, "page30": 30}
BACKUP = {"retry30": 30, "retry60": 60}
GAPS = {"lost", "echo", *BACKUP}
STEPS = (
    (0, 8, 17, 25, 72, 81),
    (0, 8, 17, 51, 80, 114),
    (0, 8, 17, 25, 44, 53),
    (0, 8, 17, 51, 80, 114),
)
FEES = (2200, 3300, 0, 2200, 0, 2200)
LIMIT = base.LIMIT
KITS = {"bell": bell_kit, "counter": counter_kit, "clock": clock_kit}


def path(long, raw=False):
    name = ("bell-short", "bell-long", "bell-early", "bell-repeat")[long]
    return (
        ROOT
        / ("artifacts" if raw else "results")
        / (name + ("-latest" if raw else "") + ".json")
    )


def versions():
    return {name: base.digest(module.package()) for name, module in KITS.items()}


def policy(arm, epoch):
    p = lab.policy("line", epoch)
    if arm.startswith("page"):
        return p | {"path": "/product/" + arm + "/", "interval": TIMED[arm]}
    return {k: p[k] for k in ("origin", "until", "item")} | {
        "budget": 6 if arm == "extra" else 4,
        "interval": 2,
    }


@contextmanager
def store():
    marker = "add_fee('Synthetic packing',2200,false)"
    require(native.ROLE.count(marker) == 1)
    replacement = """add_fee('Synthetic packing',
        file_get_contents(getenv('OW_LAB').'/lead-fee.flag')==='higher' ? 3300 : 2200,false)"""
    role = (
        native.ROLE.replace(marker, replacement)
        + """
if ($role==='bell_higher') {
    $f=getenv('OW_LAB').'/lead-fee.flag';
    if (!is_file($f) || file_put_contents($f,'higher')!==6) exit(1);
    ow_reply(['fee'=>3300]);
}
"""
    )
    original = native.shop
    run = None

    @contextmanager
    def capture():
        nonlocal run
        with original() as group:
            run = group[0]
            yield group

    with (
        patch.object(native, "ROLE", role),
        patch.object(native, "shop", capture),
        base.woo.fixture() as shop,
    ):

        def command(task):
            if task == "higher":
                return run("bell_higher")
            return shop(task)

        yield command


def call(folder, arm, action, *args, data=None):
    out = subprocess.run(
        [sys.executable, "-I", "-B", bell_kit.ZIP, action, folder / arm, *args],
        cwd=folder,
        input=c.compact(data) + b"\n" if data is not None else b"",
        capture_output=True,
        check=False,
        timeout=15,
    )
    if out.returncode:
        raise ValueError(arm, action, out.stderr[-300:])
    return json.loads(out.stdout)


def arms(case):
    return ARMS + (("echo",) if case >= 2 else ())


def measure(long):
    steps = STEPS[long]
    for mod in KITS.values():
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
        shop = stack.enter_context(store())
        for phase in ("before", "sale", "shipping"):
            first = shop(phase)
        require(first["items"]["11"]["total"] == 100000)

        def page(path):
            require(path in ("/product/page7/", "/product/page30/"))
            start = now()
            raw = shop(("insert", 11, folder / "seller"))["html"].encode()
            (block,) = base.BLOCK.findall(raw)
            log["pages"].append(
                {
                    "arm": path.split("/")[2],
                    "start": start,
                    "end": now(),
                    "block": block.decode(),
                    "read": base.identify(raw),
                }
            )
            return raw

        _, network = stack.enter_context(lab.server(folder, shop, pages=page))
        screens = {a: stack.enter_context(x.desktop()) for a in arms(long)}
        pool = stack.enter_context(ThreadPoolExecutor(22))
        list(pool.map(lambda s: s.calibrate(prefix="clock_"), screens.values()))
        log["calibration"] = [
            {v: k for k, v in s.templates.items()} for s in screens.values()
        ]

        def update(i):
            began = now()
            flag = shop(
                "higher" if i == 1 else "packing:on" if FEES[i] else "packing:off"
            )
            applied = now()
            actual = shop("cart:11")
            confirmed = now()
            require(flag["fee"] == actual["fee"] == FEES[i])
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
        epoch = log["origin"] = now() + 7900
        cfg = base.seller("change", epoch) | {"budget": 6, "ttl": 75}
        require(
            base.run(folder, "seller", "start", "--guest-cart", config=cfg)
            == [{"active": True}]
        )
        for a in arms(long):
            p = policy(a, epoch)
            log["starts"][a] = (
                lab.invoke(folder, a, "start", p)
                if a.startswith("page")
                else call(folder, a, "start", "--guest-cart", "--twice", data=p)
            )
        marks = [[] for _ in screens]

        def watch():
            wall, mono = now(), x.ms()
            while now() < epoch + LIMIT:
                lab.observe(list(screens.values()), marks, epoch)
                time.sleep(0.022)
            lab.check_drift(wall, mono)

        watcher = pool.submit(watch)
        lanes = {a: [] for a in arms(long) if not a.startswith("page")}
        locks = {a: threading.Lock() for a in lanes}

        def act(arm, action, stage, due, data=None):
            wait(due)
            with locks[arm]:
                start = now()
                r = call(folder, arm, action, "--lab", *network, data=data)
                entry = {
                    "stage": stage,
                    "action": action,
                    "due": due,
                    "start": start,
                    "reply": r,
                    "received": now(),
                }
                if r["alerts"]:
                    (alert,) = r["alerts"]
                    require(now() < alert["expires"] and alert["sku"] == lab.PRODUCT[1])
                    x.PANEL["clock_" + arm] = (
                        "OfferWatch  /  " + alert["sku"],
                        f"배송비 포함  {alert['total']:,}원",
                    )
                    entry["sent"] = now()
                    screens[arm].send("clock_" + arm, timeout=650)
                    entry["accepted"] = now()
                if arm == "echo":
                    entry["message"] = data
                lanes[arm].append(entry)

        def schedule(arm):
            if arm.startswith("page"):
                return lab.lane(
                    folder,
                    arm,
                    network,
                    screens[arm],
                    epoch,
                    attempts=120 // TIMED[arm] + 1,
                )
            act(arm, "visit", 0, epoch)
            if arm == "echo":
                for when in (30, 60, 90, 120):
                    due = epoch + when * 1000
                    wait(due)
                    msg = call(folder, "seller", "publish")
                    (stage,) = [
                        i for i, p in enumerate(log["public"]) if p["total"] == msg
                    ]
                    act(arm, "hear", stage, due, msg)
            if arm in TIMED or arm in BACKUP:
                step = TIMED.get(arm) or BACKUP[arm]
                for t in range(step, 121, step):
                    act(
                        arm,
                        "visit" if arm in TIMED else "recover",
                        None,
                        epoch + t * 1000,
                    )

        tasks = {a: pool.submit(schedule, a) for a in arms(long)}
        calls = []
        for i, t in enumerate(steps):
            wait(epoch + (t * 1000 if i else -4000))
            if i:
                update(i)
            (row,) = base.run(folder, "seller", "tick", "--lab", *network)
            notice = call(folder, "seller", "publish", "--omit-total")
            total = call(folder, "seller", "publish")
            release = now()
            require(total == notice | {"total": 100000 + FEES[i]})
            log["public"].append(
                {"sample": row, "notice": notice, "total": total, "release": release}
            )
            if i:
                for a in arms(long):
                    if a in TIMED or (a in GAPS and i == 3):
                        continue
                    due = release + (12000 if a == "late" else 0)
                    if due < epoch + LIMIT:
                        msg = notice if a in ("notice", "extra") else total
                        calls.append(pool.submit(act, a, "hear", i, due, msg))
        for task in calls:
            task.result(timeout=45)
        log["lanes"] = {}
        for a, task in tasks.items():
            output = task.result(timeout=70)
            log["lanes"][a] = (
                output if a.startswith("page") else {"status": 0, "ticks": lanes[a]}
            )
        watcher.result(timeout=30)
        log["screens"] = [lab.encode(v) for v in marks]
        for a in arms(long):
            log["stops"][a] = (
                lab.invoke(folder, a, "stop")
                if a.startswith("page")
                else call(folder, a, "stop")
            )
        require(base.run(folder, "seller", "stop") == [{"stopped": True}])
    log["orders"] = 0
    path(long, True).write_bytes(c.compact(log) + b"\n")
    return log


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    choice = cli.add_mutually_exclusive_group()
    for n, label in enumerate(("long", "early", "repeat"), 1):
        choice.add_argument(
            "--" + label, action="store_const", dest="long", const=n, default=0
        )
    cli.add_argument("--measure", action="store_true")
    args = cli.parse_args()
    if args.measure:
        data = measure(args.long)
        for arm, lane in data["lanes"].items():
            print(
                arm,
                [x["reply"]["state"] for x in lane["ticks"]],
                sum("sent" in x for x in lane["ticks"]),
            )
    else:
        print(path(args.long))
