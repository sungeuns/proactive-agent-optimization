"""Paired WooCommerce timing under matched HTML, JSON and cart budgets."""

import hashlib
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

from tools import nativewatch as native
from tools import swift, swift_kit
from tools.sale_times import require

from . import swift_store
from . import wire_live as wire

MODES = ("html", "api", "htmlbatch", "batch")
STRESS = tuple("r" + str(k) for k in range(500, 1201, 100))
CASES = ("new", "later", "blind", "delay", *STRESS, "cancel", "above")
RAW = wire.RAW
now = wire.now
c = wire.c


def source(name):
    return name if name in {"later", "blind", "cancel", "above"} else "new"


def proxy_delay(name):
    return 200 if name in STRESS or name == "delay" else 0


def batch(mode):
    return mode in ("htmlbatch", "batch")


def path(name):
    require(name in CASES)
    return RAW / ("swift-" + name + ".json")


def price(fetch, policy):
    require(policy["item"][:2] == [11, "LEAD-B"])
    raw, _ = fetch("/html/11", html=True)
    return wire.lab.price_block(raw.decode())


class Watch(wire.Watch):
    def grant(self):
        # All four arms use the SAME 14-second fallback.
        return wire.grant(self.epoch, "save")

    def execute(self, op, packet):
        agent = swift if batch(self.m) else native
        if op == "begin":
            return agent.begin(self.home, packet)
        if op == "notice":
            return agent.notice(self.home, packet)
        if op == "stop":
            return (swift.stop if batch(self.m) else native.a.stop)(self.home)
        require(op == "tick")
        reader = price if self.m in ("html", "htmlbatch") else native.launch.product
        return agent.tick(
            self.home, lambda origin: c.HTTPS(origin, self.network), reader=reader
        )


class Trial:
    def __init__(self, name, servers):
        self.name = name
        self.case = name
        self.order = CASES.index(name) % len(MODES)
        self.servers = servers
        for s in servers.values():
            s.delay_ms = proxy_delay(name)
            s.metrics.clear()

    def watch(self, home, m, q, screen):
        return Watch(home, m, q, screen, self.servers[m].lab)

    def release(self, rec, idx, event, watches, pool, invoke):
        if self.case in STRESS:
            cutoff = event["end"] * 1000 - native.a.n.SKEW - native.a.MINIMUM
            wire.wait(cutoff - int(self.case[1:]))
        require("release" not in rec)
        rec["release"] = now()
        calls = []
        for w in watches.values():
            require(not w.finished.is_set() and w.notice is None)
            w.notice = (idx, event)
            calls.append(pool.submit(invoke, w.home.name, "notice"))
        for f in calls:
            f.result(timeout=6)


def measure(cases):
    require(cases and set(cases) <= set(CASES) and len(cases) == len(set(cases)))
    collect(cases, Trial, path)


def collect(cases, make_trial, destination):
    require(not any(destination(name).exists() for name in cases))
    source_zip = (
        swift_kit.ZIP
        if swift_kit.ZIP.is_file()
        else swift_kit.ROOT / swift_kit.ZIP.name
    )
    kit = source_zip.read_bytes()
    require(kit == swift_kit.package())
    digest = hashlib.sha256(kit).hexdigest()
    registry = {}

    def callback(label, op):
        return registry[label](op)

    x = wire.t.lab.x
    x.PANEL["clock_exact"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,000원")
    x.PANEL["clock_wrong"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,001원")
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")))
        cart = folder / "cart.php"
        with zipfile.ZipFile(source_zip) as z:
            cart.write_bytes(z.read(swift_kit.PLUGIN))
            for filename in z.namelist():
                if filename.startswith("tools/") and filename != "tools/__init__.py":
                    require(
                        z.read(filename) == (swift_kit.ROOT / filename).read_bytes()
                    )
        call, read, command, key, servers = stack.enter_context(
            swift_store.store(cart, folder, MODES)
        )
        pool = stack.enter_context(ThreadPoolExecutor(14))
        screens = [stack.enter_context(x.desktop()) for _ in MODES]
        list(pool.map(lambda s: s.calibrate(prefix="clock_"), screens))
        cold = now()
        invoke = stack.enter_context(wire.wirehost.host(callback))
        startup = now() - cold
        print("Gateway ready", startup, flush=True)
        for name in cases:
            trial = make_trial(name, servers)
            row = wire.run(
                source(trial.case),
                folder,
                call,
                read,
                command,
                key,
                None,
                None,
                None,
                pool,
                screens,
                invoke,
                registry,
                MODES,
                trial=trial,
            )
            row.update(
                kit=digest,
                delay_ms=trial.servers[MODES[0]].delay_ms,
                startup=startup,
                calibration=[{v: k for k, v in s.templates.items()} for s in screens],
            )
            for mode, lane in row["lanes"].items():
                server = trial.servers[mode]
                require(server.delay_ms == row["delay_ms"])
                lane["metrics"] = list(server.metrics)
                if trial.name != trial.case:
                    lane["server"] = next(
                        i for i, m in enumerate(MODES) if servers[m] is server
                    )
                require(
                    all(
                        set(m) == {"status", "sql", "cpu_us", "callbacks"}
                        for m in lane["metrics"]
                    )
                )
            with destination(name).open("xb") as f:
                f.write(c.compact(row) + b"\n")
            print(
                name,
                {m: r["checks"][-1]["state"] for m, r in row["lanes"].items()},
                flush=True,
            )


if __name__ == "__main__":
    measure(sys.argv[1:] or CASES)
