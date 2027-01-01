"""Compare native WooCommerce signals with equal-budget agents on one real store."""

import hashlib
import sys
import tempfile
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from queue import Empty, Queue

from tools import nativewatch as n
from tools import nativewatch_kit as kit
from tools.cutoff_screen import Owner
from tools.sale_times import require

from . import agenda_live as lab
from . import nativewatch_store

a, t, c, now, wait = lab.agent, lab.t, lab.c, lab.now, lab.wait
MODES = ("html", "regular", "late", "any", "filtered", "active", "plan", "instant")
# Opening, scheduled at +2, extra operation and worker scheduling.
CASES = {
    "new": (6, False, None, "prompt"),
    "later": (13, False, None, "prompt"),
    "copy": (6, False, "edit", "prompt"),
    "detail": (13, False, "edit", "prompt"),
    "booked": (6, True, None, "prompt"),
    "planned": (13, True, None, "prompt"),
    "move": (13, True, "move", "prompt"),
    "blind": (6, True, None, "no_start"),
    "merged": (6, True, None, "deferred"),
    "delay": (6, False, None, "late"),
    "cancel": (None, True, "reset", "prompt"),
    "above": (6, False, None, "prompt"),
}
RECOVERY = {
    "sweep": (6, True, None, "deferred"),
    "lag": (6, False, None, "late"),
    "failed": (6, False, None, "fail"),
    "retry": (6, False, None, "retry"),
}
RAW = kit.ROOT / "results/measured"
LENGTH = 10


def cadence(m):
    return 10 if m in ("html", "regular") else 14


def control(home):
    """Treat the selected new signal as an instruction to spend the last permitted read now."""
    with a.memory.exclusive(home / "flight"), a.memory.exclusive(home) as fd:
        s = a.state(home)
        require(
            s["regular"]
            and s["reads"] == 1
            and s["spent"] == 0
            and s["next"] is not None
        )
        stamp = now()
        s.update(clock=stamp, next=min(s["next"], max(stamp, s["scanned"] + 1000)))
        a.memory.save(home, fd, s)
        return {"state": "requested", "next": s["next"]}


def run(case, folder, call, read, command, key, public, private, html, pool, screens):
    start, booked, extra, worker = (CASES | RECOVERY)[case]
    price = 97501 if case == "above" else 97500

    def cmd(op, **kw):
        before = now()
        r = command(op, **kw)
        return {"began": before, **r, "completed": now()}

    setup = cmd("reset")
    if setup["after"]:
        require(not cmd("deliver")["after"])
    epoch = (now() // 1000 + 4) * 1000

    def at(sec):
        return epoch + sec * 1000

    def cart():
        before = now()
        result = call("cart:11")
        return {"before": before, "result": result, "completed": now()}

    order = list(CASES | RECOVERY).index(case) % len(MODES)
    modes = MODES[order:] + MODES[:order]
    queues = {m: Queue() for m in modes}
    lanes = {m: {"checks": [], "events": []} for m in modes}
    ops = []
    rec = {
        "epoch": epoch,
        "lanes": lanes,
        "ops": ops,
        "initial": cart(),
        "preview": read()["html"],
    }

    def emit(op, opening=False, **kw):
        r = cmd(op, **kw)
        require(not r.pop("messages") and len(r["after"]) == 1)
        ops.append(r)
        if opening:
            queues["instant"].put((len(ops) - 1, None))

    def save(sec, opening=False):
        emit(
            "sale",
            opening,
            start=at(sec) // 1000,
            end=at(sec + LENGTH) // 1000,
            unit=price,
        )

    def flush(fail=False):
        # Give the HTML matcher the same snapshot timing with a free, parallel render.
        snapshot = pool.submit(read)
        r = cmd("fail", retry=worker == "retry") if fail else cmd("deliver")
        (msg,) = r.pop("messages")
        raw = msg["body"].encode()

        def event(disclose):
            return n.receive(
                raw,
                signature=msg["signature"],
                source=msg["source"],
                topic=msg["topic"],
                key=key,
                origin=c.LAB,
                product=11,
                sku="LEAD-B",
                now=msg["at"],
                disclose=disclose,
            )

        r.update(
            size=len(raw),
            accepted=msg["at"],
            event=event(True),
            current=event(False),
            html=snapshot.result()["html"],
        )
        r["ready"] = now()
        ops.append(r)
        if fail:
            return
        idx = len(ops) - 1
        for m, k in (("active", "current"), ("plan", "event")):
            queues[m].put((idx, r[k]))
        queues["any"].put((idx, None))
        tag = lab.price_block(r["html"])
        if tag["sale"] and tag["unit"] + 2500 <= 100000:
            queues["filtered"].put((idx, None))

    def sweep(offset):
        wait(at(offset) + 250)
        r = cmd("inspect")
        rec.setdefault("sweeps", []).append(r)
        if r["pending"]:
            flush()

    owners = {}
    for m, screen in zip(modes, screens, strict=True):
        lane = lanes[m]

        def send(alert, duration, lane=lane, screen=screen):
            require(alert["sku"] == "LEAD-B" and alert["total"] == 100000)
            lane["sent"] = now()
            return screen.send("clock_exact", timeout=duration)

        def close(ident, lane=lane, screen=screen):
            screen.close(ident)
            lane["closed"] = now()

        owners[m] = Owner(send, close)
    marks = [[] for _ in modes]
    stop = threading.Event()

    def observe():
        wall, mono = now(), t.lab.x.ms()
        while not stop.is_set():
            t.lab.observe(screens, marks, epoch)
            time.sleep(0.017)
        t.lab.check_drift(wall, mono)

    def timer():
        while not stop.is_set():
            for owner in owners.values():
                owner.poll()
            time.sleep(0.009)

    def watch(m):
        lane = lanes[m]
        home = folder / (case + m)
        grant = lab.policy(epoch, m) | {"reads": 2, "cadence": cadence(m)}
        use_html = m in ("html", "late", "any", "filtered")

        def reader(fetch, p):
            if use_html:
                raw, _ = fetch("/html/11", html=True)
                return lab.price_block(raw.decode())
            return n.launch.product(fetch, p)

        def tick():
            paths = iter([html if use_html else public, private])
            result = n.tick(home, lambda o: c.HTTPS(o, next(paths)), reader=reader)
            lane["checks"].append(result)
            return result

        wait(epoch)
        lane["begin"] = n.begin(home, grant, schedule=m == "plan")
        first = tick()
        require(first["state"] == "regular")
        target = first["next"]
        while target > now():
            try:
                idx, packet = queues[m].get(timeout=max(0, (target - now()) / 1000))
            except Empty:
                continue
            before = now()
            result = n.notice(home, packet) if packet is not None else control(home)
            lane["events"].append(
                {
                    "op": idx,
                    "before": before,
                    "completed": now(),
                    "state": result["state"],
                    "next": result["next"],
                }
            )
            target = result["next"]
        final = tick()
        lane["accepted"] = owners[m].deliver(final)

    require(now() < epoch)
    sampler = pool.submit(observe)
    timers = pool.submit(timer)
    tasks = [pool.submit(watch, m) for m in modes]
    try:
        if booked or extra == "edit":
            wait(at(2) + 70)
            if booked:
                save(6 if extra in ("move", "reset") else start)
            else:
                emit("edit")
            if worker != "deferred":
                flush()
        if case in RECOVERY:
            sweep(3)
        if extra in ("move", "reset"):
            wait(at(4) + 70)
            if extra == "move":
                save(start)
            else:
                emit("reset")
            flush()
        if start:
            wait(at(start) + 70)
            if booked:
                emit("start", True)
            else:
                save(start, True)
            if worker == "prompt":
                flush()
            if worker in ("fail", "retry"):
                flush(True)
            rec["active"] = cart()
            if case in RECOVERY:
                sweep(7)
                sweep(11)
            elif worker == "late":
                wait(at(start + 6))
                flush()
            wait(at(start + LENGTH - 2))
            rec["last"] = cart()
            wait(at(start + LENGTH) + 100)
            emit("end")
            wait(at(start + LENGTH + 1) + 100)
            rec["after"] = cart()
            flush()
        else:
            wait(at(15))
            rec["after"] = cart()
        for task in tasks:
            task.result(timeout=5)
        rec["finish"] = now()
        wait(now() + 320)
    finally:
        stop.set()
        sampler.result(timeout=5)
        timers.result(timeout=5)
        for owner in owners.values():
            owner.stop()
    for m, series in zip(modes, marks, strict=True):
        lanes[m]["frames"] = t.lab.encode(series)
    return rec


def measure(cases):
    require(
        kit.ZIP.read_bytes() == kit.package()
        and cases
        and set(cases) <= set(CASES | RECOVERY)
    )
    x = t.lab.x
    x.PANEL["clock_exact"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,000원")
    x.PANEL["clock_wrong"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,001원")
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")))
        cart = folder / "cart.php"
        with zipfile.ZipFile(kit.ZIP) as archive:
            cart.write_bytes(archive.read(kit.launch_kit.PLUGIN))
        call, read, command, key = stack.enter_context(nativewatch_store.store(cart))
        port, ca = stack.enter_context(lab.agenda_store.live.guard.server(folder, call))
        public = stack.enter_context(lab.next_bridge.server(folder / "public", read))
        html = stack.enter_context(lab.markup(folder / "html", read))
        pool = stack.enter_context(ThreadPoolExecutor(14))
        screens = [stack.enter_context(x.desktop()) for _ in MODES]
        list(pool.map(lambda s: s.calibrate(prefix="clock_"), screens))
        for case in cases:
            row = run(
                case,
                folder,
                call,
                read,
                command,
                key,
                public.lab,
                (int(port), ca),
                html,
                pool,
                screens,
            )
            row.update(
                kit=hashlib.sha256(kit.package()).hexdigest(),
                calibration=[{v: k for k, v in s.templates.items()} for s in screens],
            )
            print(
                case,
                {m: lane["checks"][-1]["state"] for m, lane in row["lanes"].items()},
                flush=True,
            )
            path = RAW / ("nativewatch-" + case + ".json")
            with path.open("xb") as f:
                f.write(c.compact(row) + b"\n")


if __name__ == "__main__":
    measure(sys.argv[1:])
