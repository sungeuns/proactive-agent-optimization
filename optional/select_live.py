"""Exercise the shipped ZIPs with their own HTTPS clients, through the loopback merchant only."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from threading import Event, Thread

from tools.sale_times import require

from . import packing_live as prior
from . import select_store as s

c = s.c
NAME = "select-live"
FILE = s.kit.ROOT / "results" / (NAME + ".json")
RAW = s.kit.ROOT / "artifacts" / (NAME + "-{mode}.json")
APPS = {"ordinary": s.kit.bouquet_kit, "packing": s.kit}
FAULTS = tuple(
    f"{what}-{kind}"
    for what in ("drop", "replay", "age", "strip")
    for kind in ("address", "confirm")
)
MODES = ("off", "packing", "select")
# Only the DNS / port mapping is replaced. TLS hostname and chain checks stay enabled.
BOOT = """
import socket, sys, runpy
dial = socket.create_connection
port = int(sys.argv.pop(1))
def private(address,*args,**kwargs):
    if address != ("offerwatch.invalid",443) or not 1024 <= port <= 65535:
        raise RuntimeError("Loopback merchant only")
    return dial(("127.0.0.1",port),*args,**kwargs)
socket.create_connection = private
sys.argv.pop(0)
runpy.run_path(sys.argv[0],run_name="__main__")
"""


def invoke(
    action, path, binary, link, policy=None, *, select=False, second=False, fault=False
):
    args = [sys.executable, "-I", "-B", "-c", BOOT, link[0], binary, action, path]
    if policy is not None:
        args += ["--guest-cart", "--share-list"]
        if select:
            args.append("--select")
        if second:
            args.append("--second-cart-on-rerank")
    env = {
        "SSL_CERT_FILE": link[1],
        "HOME": str(path.parent),
        "PATH": os.defpath,
        "LANG": "C.UTF-8",
    }
    child = subprocess.run(
        args,
        cwd=path.parent,
        capture_output=True,
        input=c.compact(policy),
        env=env,
        timeout=22,
        check=False,
    )
    if fault:
        require(
            child.returncode == 2
            and child.stdout == b""
            and child.stderr.startswith(b"No confirmed alert.")
        )
        return {"state": "rejected", "alerts": [], "hide": [], "next": None}
    if child.returncode:
        raise RuntimeError((action, path.name, child.stderr[:310]))
    return json.loads(child.stdout)


@contextmanager
def desktop():
    x = prior.lab.x
    for k in ("A", "B", "C", "wrong"):
        x.PANEL["bouquet_" + k] = (
            "OfferWatch  /  LEAD-" + ("A" if k == "wrong" else k),
            "배송비 포함  100,00" + ("1" if k == "wrong" else "0") + "원",
        )
    with x.desktop() as screen:
        prior.base.calibrate(screen)
        yield screen


def observe(screen, act, revoke):
    start = c.millis()
    stop = Event()
    series = []
    display = prior.b.Display(
        lambda alert, timeout: screen.send(
            "bouquet_" + alert["sku"][-1], timeout=timeout
        ),
        screen.close,
    )

    def watch():
        origin, steady = c.millis(), prior.lab.x.ms()
        while not stop.is_set():
            prior.lab.observe([screen], [series], start)
            display.poll()
            stop.wait(0.018)
        prior.lab.check_drift(origin, steady)

    thread = Thread(target=watch, daemon=True)
    thread.start()
    try:
        time.sleep(0.14)
        out = act()
        finished = c.millis()
        shown = display.deliver(out)
        time.sleep(3.62 if shown else 0.65)
        dismissed = c.millis()
        revoke()
        display.stop()
        time.sleep(0.46)
        require(thread.is_alive())
    finally:
        stop.set()
        thread.join(2)
        display.stop()
    return {
        "start": start,
        "finished": finished,
        "result": out,
        "shown": shown,
        "dismissed": dismissed,
        "frames": prior.lab.encode(series),
    }


def run(mode):
    with (
        tempfile.TemporaryDirectory(dir="/tmp") as dest,
        s.merchant(mode) as (cart, change, assign, endpoint, withhold),
        s.relay(endpoint) as (link, audit),
        desktop() as screen,
    ):
        root = Path(dest)
        programs = {}
        digest = {}
        for role, kit in APPS.items():
            programs[role] = root / kit.ZIP.name
            data = kit.package()
            programs[role].write_bytes(data)
            digest[role] = hashlib.sha256(data).hexdigest()
        change([[i, None, None, None] for i in prior.KEYS])
        clients = ["ordinary"] if mode == "off" else ["ordinary", "packing"]
        assignments = []
        for i, case in enumerate(s.field.FEES):
            for role in clients if i % 2 == 0 else clients[::-1]:
                assignments.append((case, role))
        if mode == "select":
            assignments.extend((k, "packing") for k in ("late", "rescue", *FAULTS))
        if mode != "off":
            assignments.append(("hidden", "packing"))
        epoch = int(time.time())
        grant = s.field.lab.grant(epoch * 1000, "plain")
        grant.update(times=[epoch + 10], until=epoch + 225, lead=7)
        trials = {}
        for case, role in assignments:
            path = root / (case + "-" + role)
            record = trials.setdefault(case, {})[role] = {}
            armed = invoke(
                "begin",
                path,
                programs[role],
                link,
                grant,
                select=(mode == "select" and role == "packing"),
                second=case == "rescue",
            )
            record["created"] = armed["created"]
            require(armed["state"] == "armed")
        require(not audit.rows)
        prior.wait((epoch + 6) * 1000)
        sale = int(time.time())
        require(sale <= epoch + 8)
        edits = change([[i, sale, epoch + 220, 97500] for i in prior.KEYS])
        prior.wait((epoch + 10) * 1000)
        for case, role in assignments:
            rec = trials[case][role]
            path = root / (case + "-" + role)

            def call(action, *, fault=False, path=path, role=role):
                return invoke(action, path, programs[role], link, fault=fault)

            fault = case in FAULTS or case == "hidden"
            audit.fault = case if fault else None
            fees = s.field.FEES.get(case, s.field.FEES["first"])
            if case == "hidden":
                rec["regular"] = change([[10, None, None, None]])
                fees = [0, 0, 0]
            require(assign(fees) == fees)
            rec["initial"] = [cart(f"cart:{i}")["total"] for i in prior.KEYS]
            if case in {"late", "rescue"}:

                def change_after_add(rec=rec):
                    rec["change"] = assign([0, 0, 0])

                audit.change = change_after_add
            elif case == "hidden":

                def new_sale(rec=rec):
                    withhold()
                    rec["reopened"] = change(
                        [[10, int(time.time()), epoch + 220, 97500]]
                    )

                audit.change = new_sale
            audit.rows.clear()

            def act(rec=rec, fault=fault, call=call):
                reply = call("run", fault=fault)
                rec["traffic"] = audit.rows.copy()
                return reply

            def revoke(rec=rec, path=path, call=call):
                rec["restart"] = call("tick")
                require(call("stop")["state"] == "stopped")
                require(
                    json.loads((path / "watch.json").read_bytes()) == {"stopped": True}
                )
                require(not audit.failed and audit.rows == rec["traffic"])

            rec.update(observe(screen, act, revoke))
            rec["actual"] = [cart(f"cart:{i}")["total"] for i in prior.KEYS]
            print(
                mode,
                case,
                role,
                rec["result"]["state"],
                rec["frames"]["states"],
                flush=True,
            )
        return {
            "kit": digest,
            "epoch": epoch,
            "edits": edits,
            "calibration": {v: k for k, v in screen.templates.items()},
            "cases": trials,
        }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode", choices=MODES)
    mode = cli.parse_args().mode
    dest = Path(str(RAW).format(mode=mode))
    raw = c.compact(run(mode))
    require(
        dest.resolve() == dest
        and b"Cart-Token" not in raw
        and b"X-OfferWatch-" not in raw
    )
    dest.write_bytes(raw + b"\n")
