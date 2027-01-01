"""One shared inbox, independent approvals and paired WooCommerce HTML and JSON."""

import argparse
import json
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

from tools import ack_kit, stream_kit
from tools.sale_times import require

from . import ack_live as a
from . import bell_live as b

now, wait, lab, base, c = b.now, b.wait, b.lab, b.base, b.c
GROUPS = ("native", "line", "json", "broadcast")
PEOPLE = {"one": 100000, "two": 100000, "three": 99999}
ARMS = tuple(g + "_" + k for g in GROUPS for k in PEOPLE)


def path(long, raw=False):
    return (
        b.ROOT
        / ("artifacts" if raw else "results")
        / (
            "stream-"
            + ("long" if long else "early")
            + ("-latest" if raw else "")
            + ".json"
        )
    )


def versions():
    return a.versions() | {"stream": base.digest(stream_kit.package())}


def call(folder, g, action, *args, data=None):
    out = subprocess.run(
        [sys.executable, "-I", "-B", stream_kit.ZIP, action, folder / g, *args],
        cwd=folder,
        input=c.compact(data) + b"\n" if data is not None else b"",
        capture_output=True,
        timeout=20,
        check=False,
    )
    if out.returncode:
        raise ValueError(g, action, out.stderr[-300:])
    rows = [json.loads(raw) for raw in out.stdout.splitlines()]
    require(out.stdout == b"".join(c.compact(x) + b"\n" for x in rows))
    if action in ("visit", "run"):
        require(sorted(r["member"] for r in rows) == sorted(PEOPLE))
        return rows
    (row,) = rows
    return row


def measure(long):
    steps = b.STEPS[1 if long else 2]
    for mod in (*b.KITS.values(), ack_kit, stream_kit):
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
        epoch = log["origin"] = now() + 11000
        cfg = base.seller("change", epoch) | {"budget": 6, "ttl": 75}
        require(
            base.run(folder, "seller", "start", "--guest-cart", config=cfg)
            == [{"active": True}]
        )
        p = b.policy("amount", epoch)
        config = log["config"] = {
            "origin": p["origin"],
            "product": p["item"][:2],
            "until": p["until"],
        }
        log["policies"] = {
            k: p | {"item": [*p["item"][:2], price]} for k, price in PEOPLE.items()
        }
        lanes = log["lanes"] = {arm: [] for arm in ARMS}
        wires = log["wire"] = {g: [] for g in GROUPS}

        def register(g):
            require(
                a.invoke(
                    folder,
                    g,
                    "start",
                    "--sender",
                    data=config | {"interval": 2, "attempts": 3},
                )
                == {"active": "sender"}
            )
            require(call(folder, g, "start", data=config) == {"active": "inbox"})
            return {
                k: call(folder, g, "join", k, "--guest-cart", "--twice", data=policy)
                for k, policy in log["policies"].items()
            }

        log["starts"] = dict(zip(GROUPS, pool.map(register, GROUPS), strict=True))
        marks = [[] for _ in screens]

        def watch():
            wall, mono = now(), x.ms()
            while now() < epoch + b.LIMIT:
                lab.observe(list(screens.values()), marks, epoch)
                time.sleep(0.022)
            lab.check_drift(wall, mono)

        watcher = pool.submit(watch)

        def deliver(g, i):
            wait(epoch if not i else log["public"][i]["release"])
            args = []
            if i:
                use_page = g in ("native", "line")
                pub = log["public"][i]
                message = pub["notice" if use_page else "total"]
                require(a.invoke(folder, g, "queue", data=message) is None)
                packet = a.invoke(folder, g, "next")
                sent = now()
                extra = ("--page", folder / (g + str(i) + ".html")) if use_page else ()
                receipt = call(folder, g, "store", *extra, data=packet)
                stored = now()
                require(a.invoke(folder, g, "ack", data=receipt) is None)
                wires[g].append(
                    {
                        "packet": packet,
                        "sent": sent,
                        "receipt": receipt,
                        "stored": stored,
                        "settled": now(),
                    }
                )
                if g == "broadcast":
                    args.append("--broadcast")
            started = now()
            rows = call(
                folder,
                g,
                "run" if i else "visit",
                "--guest-cart",
                "--lab",
                *network,
                *args,
            )
            received = now()
            for r in rows:
                arm = g + "_" + r["member"]
                require(r["state"] in ("same", "done", "checked", "skip"))
                entry = {"stage": i, "start": started, "received": received, "reply": r}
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
                lanes[arm].append(entry)

        tasks = [pool.submit(deliver, g, 0) for g in GROUPS]
        for i, t in enumerate(steps):
            wait(epoch + (t * 1000 if i else -4000))
            if i:
                update(i)
            (sample,) = base.run(folder, "seller", "tick", "--lab", *network)
            notice = b.call(folder, "seller", "publish", "--omit-total")
            total = b.call(folder, "seller", "publish")
            require(total == notice | {"total": 100000 + b.FEES[i]})
            began = now()
            page = shop(("insert", 11, folder / "seller"))["html"].encode()
            (block,) = base.BLOCK.findall(page)
            plain = page.replace(block, b"")
            log["pages"].append(
                {
                    "at": began,
                    "native": base.identify(plain),
                    "line": base.identify(page),
                    "block": block.decode(),
                }
            )
            (folder / ("native" + str(i) + ".html")).write_bytes(plain)
            (folder / ("line" + str(i) + ".html")).write_bytes(page)
            log["public"].append(
                {"sample": sample, "notice": notice, "total": total, "release": now()}
            )
            if i:
                tasks.extend(pool.submit(deliver, g, i) for g in GROUPS)
        for task in tasks:
            task.result(timeout=30)
        watcher.result(timeout=85)
        log["screens"] = [lab.encode(v) for v in marks]

        def close(g):
            require(a.invoke(folder, g, "next") is None)
            require(a.invoke(folder, g, "stop", "--sender") == {"stopped": True})
            stops = {k: call(folder, g, "stop", k) for k in PEOPLE}
            require(call(folder, g, "stop") == {"stopped": True})
            return stops

        log["stops"] = dict(zip(GROUPS, pool.map(close, GROUPS), strict=True))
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
