"""Time one synthetic WooCommerce → isolated OpenClaw → local desktop path."""

import hashlib
import json
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

from tools import nativewatch as n
from tools import nativewatch_kit as kit
from tools.cutoff_screen import Owner
from tools.sale_times import require

from . import nativewatch_live as base
from . import wire_store, wirehost

lab, t, c, now, wait = base.lab, base.t, base.c, base.now, base.wait
RAW = base.RAW
MODES = ("html", "regular", "filtered", "active", "plan", "save")
CASES = (
    "new",
    "later",
    "detail",
    "move",
    "blind",
    "merged",
    "delay",
    "failed",
    "retry",
    "cancel",
    "above",
)
HTML = ("html", "filtered")
REPEAT = ("save", "unpacked", "warm")
FOLLOWUP = ("new", "later", "move", "blind", "merged", "failed", "cancel", "above")


def grant(q, m):
    return lab.policy(q, m) | {"reads": 2, "cadence": base.cadence(m)}


def action(home, m, op, network, packet):
    """The trusted worker owns both the grant and the store connection."""
    if m in HTML or m == "warm":
        if op == "begin":
            return n.begin(home, packet)
        if op == "stop":
            return n.a.stop(home)
        if op == "notice":
            if m == "warm":
                return n.notice(home, packet)
            require(m == "filtered" and packet is None)
            return base.control(home)

        def block(fetch, p):
            raw, _ = fetch("/html/11", html=True)
            return lab.price_block(raw.decode())

        endpoints = iter(network)
        return n.tick(
            home,
            lambda o: c.HTTPS(o, next(endpoints)),
            reader=n.launch.product if m == "warm" else block,
        )

    flags = {
        "begin": ["--guest-cart", "--recheck", "--updates", "--moves", "4"]
        + (["--schedule"] if m == "plan" else []),
        "notice": [],
        "stop": [],
        "tick": ["--lab", *(str(v) for pair in network for v in pair)],
    }
    return json.loads(
        subprocess.check_output(
            [
                sys.executable,
                "-I",
                "-B",
                home.parent / "code" if m == "unpacked" else kit.ZIP,
                op,
                home,
                *flags[op],
            ],
            input=c.compact(packet) if packet is not None else b"",
            timeout=12,
        )
    )


class Watch:
    def __init__(self, home, m, epoch, screen, network):
        self.home, self.m, self.epoch = home, m, epoch
        self.network = network
        self.lane = lane = {"checks": [], "events": [], "calls": [], "accepted": False}
        self.notice = None
        self.finished = threading.Event()
        self.error = None

        def send(alert, duration):
            require(alert["sku"] == "LEAD-B" and alert["total"] == 100000)
            lane["sent"] = now()
            return screen.send("clock_exact", timeout=duration)

        def close(ident):
            screen.close(ident)
            lane["closed"] = now()

        self.owner = Owner(send, close)

    def __call__(self, op):
        try:
            return self.handle(op)
        except Exception as error:
            self.error = error
            self.finished.set()
            raise

    def grant(self):
        return grant(self.epoch, self.m)

    def execute(self, op, packet):
        return action(self.home, self.m, op, self.network, packet)

    def handle(self, op):
        before = now()
        lane = self.lane
        packet = None
        if op == "begin":
            packet = self.grant()
        if op == "notice":
            idx, packet = self.notice
            self.notice = None
        if op == "display":
            require(not lane["accepted"] and len(lane["checks"]) == 2)
            lane["accepted"] = self.owner.deliver(lane["checks"][-1])
            reply = {}
        else:
            r = self.execute(op, packet)
            alerts = r.get("alerts", [])
            reply = {
                "state": r["state"],
                "alerts": len(alerts),
                "next": r.get("next"),
                "hide": alerts[0]["hide_by"] if alerts else None,
            }
            if op == "begin":
                lane["begin"] = r
            elif op == "tick":
                lane["checks"].append(r)
            elif op == "notice":
                lane["events"].append(
                    {
                        "op": idx,
                        "before": before,
                        "completed": now(),
                        "state": r["state"],
                        "next": r["next"],
                    }
                )
            else:
                require(
                    op == "stop"
                    and r == {"state": "stopped", "alerts": [], "hide": [1]}
                )
                self.owner.stop()
        lane["calls"].append(
            {"op": op, "before": before, "completed": now(), "reply": reply}
        )
        if op == "display" or (
            op == "tick" and not reply["alerts"] and reply["next"] is None
        ):
            self.finished.set()
        return reply


def run(
    case,
    folder,
    call,
    read,
    command,
    key,
    public,
    private,
    html,
    pool,
    screens,
    invoke,
    registry,
    group,
    *,
    trial=None,
):
    start, booked, extra, worker = (base.CASES | base.RECOVERY)[case]
    price = 97501 if case == "above" else 97500

    def cmd(op, **kw):
        before = now()
        r = command(op, **kw)
        return {"began": before, **r, "completed": now()}

    setup = cmd("reset")
    if setup["after"]:
        require(not cmd("deliver")["after"])
    epoch = (now() // 1000 + 3) * 1000

    def at(sec):
        return epoch + sec * 1000

    def cart():
        before = now()
        result = call("cart:11")
        return {"before": before, "result": result, "completed": now()}

    order = (FOLLOWUP if group == REPEAT else CASES).index(case) % len(group)
    if trial is not None:
        order = trial.order
    modes = group[order:] + group[:order]
    watches = {}
    for m, screen in zip(modes, screens, strict=True):
        label = (trial.name if trial is not None else case) + "-" + m
        require(label not in registry)
        if trial is not None:
            registry[label] = watches[m] = trial.watch(folder / label, m, epoch, screen)
            continue
        net = html if m in HTML else public
        registry[label] = watches[m] = Watch(
            folder / label, m, epoch, screen, (net, private)
        )
    ops = []
    rec = {
        "epoch": epoch,
        "ops": ops,
        "lanes": {m: w.lane for m, w in watches.items()},
        "initial": cart(),
        "preview": read()["html"],
    }
    tasks = []

    def push(m, packet):
        if m not in watches:
            return
        w = watches[m]
        if w.finished.is_set():
            return
        require(w.notice is None)
        w.notice = (len(ops) - 1, packet)
        tasks.append(pool.submit(invoke, w.home.name, "notice"))

    def emit(op, **kw):
        r = cmd(op, **kw)
        require(not r.pop("messages") and len(r["after"]) == 1)
        ops.append(r)
        if r["capture"]:
            (snapshot,) = r["capture"]
            event = snapshot["event"]
            n.validate(event, grant(epoch, "save"), snapshot["at"])
            if trial is not None:
                tasks.append(
                    pool.submit(
                        trial.release, rec, len(ops) - 1, event, watches, pool, invoke
                    )
                )
                return
            for method in modes:
                if method in REPEAT:
                    push(method, event)

    def save(sec):
        emit(
            "sale", start=at(sec) // 1000, end=at(sec + base.LENGTH) // 1000, unit=price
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
        if fail or trial is not None:
            return
        for m, k in (("active", "current"), ("plan", "event")):
            push(m, r[k])
        tag = lab.price_block(r["html"])
        if tag["sale"] and tag["unit"] + 2500 <= 100000:
            push("filtered", None)

    def sweep(offset):
        wait(at(offset) + 250)
        r = cmd("inspect")
        rec.setdefault("sweeps", []).append(r)
        if r["pending"]:
            flush()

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
            for w in watches.values():
                w.owner.poll()
            time.sleep(0.009)

    def launch(m):
        wait(epoch)
        result = invoke(watches[m].home.name, "begin")
        require(result["state"] == "armed")

    require(now() < epoch)
    sampler = pool.submit(observe)
    timers = pool.submit(timer)
    tasks.extend(pool.submit(launch, m) for m in modes)
    try:
        if booked or extra == "edit":
            wait(at(2) + 70)
            if booked:
                save(6 if extra in ("move", "reset") else start)
            else:
                emit("edit")
            if worker != "deferred":
                flush()
        if case in base.RECOVERY:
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
                emit("start")
            else:
                save(start)
            if worker == "prompt":
                flush()
            if worker in ("fail", "retry"):
                flush(True)
            rec["active"] = cart()
            if case in base.RECOVERY:
                sweep(7)
                sweep(11)
            elif worker == "late":
                wait(at(start + 6))
                flush()
            wait(at(start + base.LENGTH - 2))
            rec["last"] = cart()
            wait(at(start + base.LENGTH) + 100)
            emit("end")
            wait(at(start + base.LENGTH + 1) + 100)
            rec["after"] = cart()
            flush()
        else:
            wait(at(15))
            rec["after"] = cart()
        for task in tasks:
            task.result(timeout=5)
        for w in watches.values():
            require(w.finished.wait(4), "Missing gateway result")
            if w.error:
                raise w.error
        rec["finish"] = now()
        wait(now() + 320)
    finally:
        stop.set()
        sampler.result(timeout=5)
        timers.result(timeout=5)
        for w in watches.values():
            w.owner.stop()
    for m, series in zip(modes, marks, strict=True):
        watches[m].lane["frames"] = t.lab.encode(series)
    list(pool.map(lambda w: invoke(w.home.name, "stop"), watches.values()))
    return rec


def measure(cases, *, repeat=False):
    group = REPEAT if repeat else MODES
    prefix = "wire-repeat-" if repeat else "wire-"
    if repeat:
        require(set(cases) <= set(FOLLOWUP))
    require(
        kit.ZIP.read_bytes() == kit.package() and cases and set(cases) <= set(CASES)
    )
    require(len(cases) == len(set(cases)))
    require(all(not (RAW / (prefix + case + ".json")).exists() for case in cases))
    registry = {}

    def callback(label, op):
        return registry[label](op)

    x = t.lab.x
    x.PANEL["clock_exact"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,000원")
    x.PANEL["clock_wrong"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,001원")
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")))
        cart = folder / "cart.php"
        with zipfile.ZipFile(kit.ZIP) as archive:
            cart.write_bytes(archive.read(kit.launch_kit.PLUGIN))
            if repeat:
                for name in archive.namelist():
                    if (
                        name.startswith("tools/")
                        and name.endswith(".py")
                        and not name.endswith("/__init__.py")
                    ):
                        require((kit.ROOT / name).read_bytes() == archive.read(name))
                archive.extractall(folder / "code")
        call, read, command, key = stack.enter_context(wire_store.store(cart))
        port, ca = stack.enter_context(lab.agenda_store.live.guard.server(folder, call))
        public = stack.enter_context(lab.next_bridge.server(folder / "public", read))
        html = stack.enter_context(lab.markup(folder / "html", read))
        pool = stack.enter_context(ThreadPoolExecutor(14))
        screens = [stack.enter_context(x.desktop()) for _ in group]
        list(pool.map(lambda s: s.calibrate(prefix="clock_"), screens))
        cold = now()
        invoke = stack.enter_context(wirehost.host(callback))
        startup = now() - cold
        print("Gateway ready", startup, flush=True)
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
                invoke,
                registry,
                group,
            )
            row.update(
                startup=startup,
                kit=hashlib.sha256(kit.package()).hexdigest(),
                calibration=[{v: k for k, v in s.templates.items()} for s in screens],
            )
            print(
                case,
                {m: lane["checks"][-1]["state"] for m, lane in row["lanes"].items()},
                flush=True,
            )
            path = RAW / (prefix + case + ".json")
            with path.open("xb") as f:
                f.write(c.compact(row) + b"\n")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--repeat"]:
        measure(sys.argv[2:] or FOLLOWUP, repeat=True)
    else:
        measure(sys.argv[1:] or CASES)
