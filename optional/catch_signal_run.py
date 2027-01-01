"""Opt-in, real-time private WooCommerce and 44-screen Signal collector."""

import base64
import sys
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import offerwatch_catch_sync_lab as station

from . import catch_signal_client as device
from . import catch_signal_lab as lab
from . import catch_signal_screen as display
from . import catch_signal_shop as merchant
from . import native_display
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

PLAN = ROOT / "research/catch-signal-plan.ko.md"
FILE = ROOT / "results/measured/catch-signal.json"
GROUPS = {f"{arm}-{n}": (arm, n) for arm in device.ARMS for n in (1, 10)}
LABELS = {f"{name}-{i}": (name, i) for name, (_, n) in GROUPS.items() for i in range(n)}
SERIES, now, until = device.SERIES, device.now, device.until
seller = device.wire.seller


def sources():
    return {
        "plan": digest(PLAN.read_bytes()),
        "collector": digest(Path(__file__).read_bytes()),
        "shop": merchant.sources(),
        "prior": digest(canonical(merchant.prior.sources())),
        **{
            mod.__name__: digest(Path(mod.__file__).read_bytes())
            for mod in (
                native_display,
                device,
                lab,
                display,
                device.wire,
                device.sync,
                device.cart,
                station,
            )
        },
    }


def compact(row):
    return base64.b64encode(zlib.compress(canonical(row), 6)).decode("ascii")


class Publisher:
    def __init__(self, shop, path):
        self.shop = shop
        self.path = path
        self.index = 0
        self.current = None
        self.services = {}

    def evidence(self, obj):
        if obj == {"op": "latest"}:
            return self.current or {"status": "hold"}
        need(obj == {"op": "cart", "sku": device.SKU})
        return self.shop.quote()

    def save(self, prices, mode="normal"):
        start = now()
        self.current = None
        row = self.shop.save(*prices)
        row.update(start=start, prepared=now())
        if row["observed"] != row["saved"] // 1000:
            row["hold"] = "clock"
            return row
        proof = seller.publish(SERIES, self.path, row["csv"].encode("ascii"))
        row.update(posted=now(), receipt=proof)
        self.current = {
            "profile": seller.PROFILE,
            "series": SERIES,
            "saved": row["saved"],
            "sale": row["sale"],
            "sha256": proof["sha256"],
        }
        self.index += 1
        for name, s in self.services.items():
            s.publish(
                self.index, mode if GROUPS[name][0] in device.STREAMS else "normal"
            )
        row["notified"] = now()
        return row

    def set_online(self, online):
        for s in self.services.values():
            s.online(online)
        return now()

    def echo(self, row):
        if "notified" in row:
            until(row["notified"] + 200)
            for name, s in self.services.items():
                if GROUPS[name][0] == "echo":
                    s.echo()
            row["echo"] = now()

    def pulse(self, abort, start, period, waves):
        cpu = time.thread_time_ns()
        times = []
        for at in range(start + 2500, start + period * waves, 5000):
            if abort.wait(max(0, at - now()) / 1000):
                break
            for name, s in self.services.items():
                if GROUPS[name][0] in device.STREAMS:
                    s.pulse()
            times.append(now())
        return {"times": times, "cpu_us": (time.thread_time_ns() - cpu) // 1000}


def trial(publisher, screens, base, cycle, quick):
    rise, drop = (2000, 4000) if quick else (60000, 120000)
    outage = cycle == 12
    high = (98000, 4000) if cycle % 2 else (95000, 7000)
    until(base + rise + 15)
    upper = publisher.save(high)
    publisher.echo(upper)
    low_at = base + drop + 15
    until(low_at - 850)
    screens.start()
    down = up = None
    if outage:
        until(low_at - 100)
        down = publisher.set_online(False)
    until(low_at)
    mode = {4: "drop", 8: "double"}.get(cycle, "normal")
    low = publisher.save((95000, 4000), mode)
    publisher.echo(low)
    if outage:
        until(down + 2000)
        up = publisher.set_online(True)
    until(low["saved"] + 5150)
    frames = screens.finish()
    scores = {
        k: display.grade(row, low["saved"], low["sale"]) for k, row in frames.items()
    }
    result = {
        "round": cycle,
        "start": base,
        "rise": upper,
        "drop": low,
        "mode": mode,
        "down": down,
        "up": up,
        "frames": compact(frames),
        "scores": scores,
        "traffic": {name: s.stats() for name, s in publisher.services.items()},
    }
    counts = {
        name: sum(
            scores[k]["timely"] for k, (group, _) in LABELS.items() if name == group
        )
        for name in GROUPS
    }
    print(
        "wave",
        cycle,
        low.get("hold", "OK"),
        "saved→published",
        low.get("posted", 0) - low["saved"],
        counts,
        "gap",
        max(score["gap_ms"] for score in scores.values()),
        "unknown",
        sum(score["unknown"] for score in scores.values()),
        flush=True,
    )
    return result


def observe(publisher, screens, root, profile, progress):
    quick = profile != "hour"
    cycles = {"hour": list(range(1, 13)), "smoke": [1, 4, 8, 12], "first": [1]}[profile]
    period = 12000 if quick else 300000
    until((now() // 1000 + 1) * 1000 + 15)
    first = publisher.save((95000, 4000))
    need("receipt" in first)
    hosts = publisher.services
    clients = {
        label: device.Device(root, hosts[name], GROUPS[name][0], label, i, screens)
        for label, (name, i) in LABELS.items()
    }
    start = (now() // 1000 + 2) * 1000
    report = {
        "initial": first,
        "profile": profile,
        "start": start,
        "period": period,
        "waves": [],
        "templates": screens.templates,
    }
    abort = threading.Event()
    print("armed for", start, "duration", period * len(cycles), flush=True)
    with device.transports(), ThreadPoolExecutor(len(clients) + 1) as pool:
        pulse = pool.submit(publisher.pulse, abort, start, period, len(cycles))
        jobs = {
            k: pool.submit(c.run, start, period, len(cycles), abort)
            for k, c in clients.items()
        }
        try:
            for i, cycle in enumerate(cycles):
                doc = trial(publisher, screens, start + i * period, cycle, quick)
                report["waves"].append(doc)
                for job in jobs.values():
                    if job.done():
                        job.result()
                if progress:
                    with (progress / f"round-{cycle}.json").open("xb") as f:
                        f.write(canonical(doc))
            report["pulses"] = pulse.result()
            report["devices"] = {k: compact(j.result()) for k, j in jobs.items()}
            report["finished"] = now()
        finally:
            abort.set()
    publisher.set_online(False)
    need(all(s.drain() for s in hosts.values()))
    report["stats"] = {name: s.stats() for name, s in hosts.items()}
    report["journal"] = publisher.path.read_text("ascii")
    return report


def measure(profile, progress=None):
    with (
        TemporaryDirectory(dir=ROOT / "artifacts") as tmp,
        merchant.store() as shop,
        display.Screens(list(LABELS), sku=device.SKU) as screens,
        ExitStack() as ctx,
    ):
        root = Path(tmp).resolve()
        shopdir = root / "shop"
        shopdir.mkdir(mode=0o700)
        pub = Publisher(shop, shopdir / "public.jsonl")
        for name in GROUPS:
            pub.services[name] = ctx.enter_context(
                lab.host(SERIES, pub.path, pub.evidence)
            )
        report = observe(pub, screens, root, profile, progress)
    report.update(
        before=shop.before,
        after=shop.after,
        versions=shop.versions,
        workers=merchant.COUNT,
    )
    return report


def run(profile):
    source = sources()
    print("source", digest(canonical(source)), flush=True)
    progress = None
    if profile == "hour":
        need(FILE.resolve() == FILE and not FILE.exists())
        progress = ROOT / "artifacts" / ("signal-run-" + str(now()))
        progress.mkdir(mode=0o700)
        print("temporary wave logs", progress, flush=True)
    report = measure(profile, progress)
    report["sources"] = source
    raw = canonical(report)
    if progress:
        with (progress / "measured.json").open("xb") as f:
            f.write(raw)
    exact(source, sources())
    if profile == "hour":
        with FILE.open("xb") as f:
            f.write(raw)
    else:
        print(
            {
                k: (v["bytes"], v["sync"], v["busy"], v["check"], v["errors"])
                for k, v in report["stats"].items()
            }
        )
    print("done", len(raw), digest(raw), flush=True)


if __name__ == "__main__":
    need(sys.argv[1:] in (["--hour"], ["--smoke"], ["--first"]))
    run(sys.argv[1][2:])
