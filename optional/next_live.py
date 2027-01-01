"""Paired Next trials. Each event starts a fresh copy of the kit, with real guest cart traffic."""

import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
from threading import Event

from tools import next_kit as kit
from tools import next_sale as n
from tools.cutoff_screen import Owner
from tools.sale_times import require

from . import cutoff_live as t
from . import next_store

b, c, lab, now, wait = t.b, t.c, t.lab, t.now, t.wait
CASES = ("full", "lost", "retro", "steady")
MODES = (
    "native",
    "dated",
    "eager",
    "cart",
    "limited",
    "changed",
    "html",
    "json",
    "one",
    "below",
    "revoked",
)
KITS = ("html", "json", "one", "below", "revoked")


def path(case, raw=False):
    require(case in CASES)
    return (
        b.ROOT
        / ("artifacts" if raw else "results")
        / ("next-" + case + ("-latest" if raw else "") + ".json")
    )


def plan(case):
    # sec, action, effective start or None, effective end, publicly delivered
    seq = [
        (0, "existing", -20, 80, True),
        (5, "edit", -20 if case == "full" else 2, 100, True),
    ]
    if case != "steady":
        seq.extend(
            [
                (11, "clear", None, None, case == "full"),
                (
                    16,
                    "new",
                    2 if case == "retro" else 16,
                    100 if case == "retro" else 35,
                    True,
                ),
                (20, "replay", None, None, True),
                (24, "close", None, None, True),
            ]
        )
    else:
        seq.extend([(11, "extend", 2, 110, True), (17, "close", None, None, True)])
    return seq


def grant(mode, ts):
    return {
        "origin": c.LAB,
        "item": [11, "LEAD-B", 99999 if mode == "below" else 100000],
        "until": ts // 1000 + 180,
        "budget": 1 if mode in ("limited", "one") else 4,
        "shipping": 2500,
        "interval": 1,
    }


def invoke(home, action, msg, network):
    flags = {
        "begin": ["--guest-cart", "--new-sale"],
        "stop": [],
        "hear": ["--lab", str(network[0]), str(network[1])],
    }
    data = subprocess.check_output(
        [sys.executable, "-I", "-B", kit.ZIP, action, home, *flags[action]],
        input=c.compact(msg),
        timeout=9,
    )
    return json.loads(data)


def plain(page):
    raw = n.DATA.sub("", page["html"])
    require("offerwatch-next" not in raw and raw.startswith('<p class="price">'))
    prices = re.findall(r"<bdi>([0-9,]+)<span", raw)
    sale = "<ins " in raw
    require(len(prices) == 1 + sale and sale == ("<del " in raw))
    return sale, int(prices[-1].replace(",", ""))


def baseline(mode, lane, step, p, network):
    """Keep the alternative readers entirely inside the offline trial."""
    ts = now()
    msg = step["page"]
    sale, unit = plain(msg)
    d = {"state": "skip", "traffic": [], "alerts": [], "hide": [], "at": ts}
    if mode in ("cart", "eager", "limited", "changed"):
        public = [unit, msg["from"], msg["until"]]
        prior = lane.get("public")
        lane["public"] = public
        if step["action"] == "existing" or (mode == "changed" and prior == public):
            return d
    if not sale:
        lane["regular"] = True
        d["hide"] = [1] if step["action"] == "close" and lane["sent"] else []
        return d
    if (
        lane["sent"]
        or lane["spent"] >= p["budget"]
        or unit + p["shipping"] > p["item"][2]
    ):
        return d
    if mode == "native" and not lane["regular"]:
        return d
    if mode == "dated" and (
        not msg["from"]
        or datetime.fromisoformat(msg["from"]).timestamp() * 1000
        <= lane["created"] + n.SKEW
    ):
        return d
    fetch = c.HTTPS(c.LAB, network)
    values, (_, proof) = n.quote(fetch, p, lambda: None)
    lane["spent"] += 1
    stamp = now()
    d.update(state="read", checked=stamp, values=values, traffic=fetch.traffic)
    if values[0] != unit or values[-1] > p["item"][2]:
        return d
    expiry = stamp + 30000
    if mode in ("cart", "limited", "eager", "changed"):
        d["proof"] = n.verify(proof, p, stamp)
        if proof["regular_at"] * 1000 <= lane["created"] + n.SKEW:
            return d
        expiry = n.bound(stamp, p, proof)
    if mode == "dated":
        expiry = min(
            expiry,
            int(datetime.fromisoformat(msg["until"]).timestamp() * 1000) - n.SKEW,
        )
    if stamp + n.MINIMUM <= expiry:
        d.update(
            state="checked",
            alerts=[
                {
                    "number": 1,
                    "total": values[-1],
                    "sku": "LEAD-B",
                    "checked": stamp,
                    "expires": expiry,
                    "hide_by": min(expiry - n.k.GUARD, stamp + 9000),
                }
            ],
        )
    return d


def packet(step, mode):
    page = step["page"]
    if "cancel" in step:
        return step["cancel"]
    if not page["data"]:
        return None
    return {"origin": c.LAB} | (
        {"html": page["html"]} if mode == "html" else {"offer": page["data"]}
    )


def run(case):
    require(kit.ZIP.read_bytes() == kit.package())
    x = lab.x
    x.PANEL["clock_exact"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,000원")
    x.PANEL["clock_wrong"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,001원")
    series = plan(case)
    record = {
        "kit": b.base.digest(kit.package()),
        "case": case,
        "steps": [],
        "lanes": {},
    }
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")))
        call, change, read = stack.enter_context(next_store.store())
        change()
        record["base"] = call("cart:11")
        port, ca = stack.enter_context(next_store.live.guard.server(folder, call))
        network = (int(port), ca)
        pool = stack.enter_context(ThreadPoolExecutor(len(MODES) + 3))
        offset = CASES.index(case) * 2
        order = MODES[offset:] + MODES[:offset]
        screens = {arm: stack.enter_context(x.desktop()) for arm in order}
        list(pool.map(lambda s: s.calibrate(prefix="clock_"), screens.values()))
        record["calibration"] = {
            m: {v: k for k, v in s.templates.items()} for m, s in screens.items()
        }
        epoch = record["epoch"] = (now() // 1000 + 6) * 1000
        finish = record["limit"] = series[-1][0] * 1000 + 2500
        change(epoch // 1000 - 20, epoch // 1000 + 80)
        record["prior"] = call("cart:11")
        record["before"] = now()
        owners = {}
        marks = {m: [] for m in screens}

        def setup(m):
            lane = record["lanes"][m] = {
                "events": [],
                "regular": False,
                "spent": 0,
                "sent": [],
                "closed": [],
            }
            p = grant(m, epoch)
            if m in KITS:
                lane.update(invoke(folder / m, "begin", p, network))
                if m == "revoked":
                    lane["stopped"] = invoke(folder / m, "stop", {}, network)
            else:
                lane["created"] = now()
            if m == "eager":
                fetch = c.HTTPS(c.LAB, network)
                values, (_, proof) = n.quote(fetch, p, lambda: None)
                lane["start"] = {
                    "traffic": fetch.traffic,
                    "values": values,
                    "proof": proof,
                }
                lane["spent"] += 1

            def send(alert, duration):
                require(alert["total"] == 100000 and alert["sku"] == "LEAD-B")
                at = now()
                ident = screens[m].send("clock_exact", timeout=duration)
                lane["sent"].append([at, now(), ident, duration])
                return ident

            def close(ident):
                at = now()
                screens[m].close(ident)
                lane["closed"].append([at, now(), ident])

            owners[m] = Owner(send, close)

        list(pool.map(setup, order))
        require(now() < epoch)
        stopped = Event()

        def observe():
            wall, mono = now(), x.ms()
            while now() < epoch + finish and not stopped.is_set():
                lab.observe(list(screens.values()), list(marks.values()), epoch)
                time.sleep(0.017)
            lab.check_drift(wall, mono)

        def timers():
            while now() < epoch + finish and not stopped.is_set():
                for owner in owners.values():
                    owner.poll()
                time.sleep(0.008)

        def notify(m):
            lane = record["lanes"][m]
            at = now()
            if m == "revoked":
                require(n.memory.current(folder / m) == {"stopped": True})
                return
            if m in KITS:
                msg = packet(step, m)
                if not msg:
                    return
                d = invoke(folder / m, "hear", msg, network)
                lane["spent"] = d.get("spent", lane["spent"])
            else:
                d = baseline(m, lane, step, grant(m, epoch), network)
            arrived = now()
            ok = owners[m].deliver(d)
            lane["events"].append(
                {"kind": kind, "at": at, "reply": d, "arrived": arrived, "sent": ok}
            )

        watching = pool.submit(observe)
        ticking = pool.submit(timers)
        try:
            ref = None
            for sec, kind, start, end, deliver in series:
                wait(epoch + sec * 1000)
                step = {"action": kind, "began": now()}
                if kind == "replay":
                    step["page"] = record["steps"][-1]["page"]
                else:
                    if kind != "existing":
                        if start is None:
                            change()
                        else:
                            change(epoch // 1000 + start, epoch // 1000 + end)
                    step["saved"] = now()
                    step["actual"] = call("cart:11")
                    step["confirmed"] = now()
                    step["page"] = read()
                    if step["page"]["data"]:
                        ref = step["page"]["data"]["instance"]
                    elif deliver:
                        step["cancel"] = {
                            "origin": c.LAB,
                            "product": 11,
                            "cancel": ref,
                            "read": now() // 1000,
                        }
                step["ready"] = now()
                record["steps"].append(step)
                if deliver:
                    list(pool.map(notify, order))
                step["finished"] = now()
                print(case, kind, step["finished"] - epoch, flush=True)
            watching.result(timeout=6)
            ticking.result(timeout=5)
        finally:
            stopped.set()
            for owner in owners.values():
                owner.stop()
        record["frames"] = {m: lab.encode(series) for m, series in marks.items()}
    path(case, True).write_bytes(c.compact(record) + b"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=CASES)
    run(parser.parse_args().case)
