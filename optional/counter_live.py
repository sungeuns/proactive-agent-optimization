"""Native Woo single-product template, independent merchant and agent clocks."""

import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from threading import Lock

from tools import clock_kit, counter_kit
from tools import store_clock as c
from tools.sale_times import require

from . import counter_woo as woo
from . import unsignalled_live as lab
from .revisit_live import digest, wait

ROOT = lab.ROOT
OUT = ROOT / "results/counter-live.json"
RAW = ROOT / "artifacts/counter-latest.json"
MODES = ("native", "fast", "slow", "change", "direct", "ample")
ARMS = {f"{mode}-{period}": (mode, period) for period in (7, 30) for mode in MODES}
JOBS = {"fast": (8, 16, 16), "slow": (60, 3, 75), "change": (5, 5, 60)}
STEPS = (0, 17, 51, 80, 114)
SHORT = (0, 17, 25, 72, 81)
SHORT_RAW = RAW.with_name("counter-short-latest.json")
SHORT_OUT = OUT.with_name("counter-short.json")
BLOCK = re.compile(rb'<div class="offerwatch-counter"[^>]*>.*?</div>', re.DOTALL)
now = c.millis
LIMIT = 124000


def policy(arm, origin):
    mode, period = ARMS[arm]
    return lab.policy("line", origin) | {
        "interval": period,
        "path": f"/product/{arm}/",
        "budget": 18 if mode == "ample" else 4,
    }


def seller(job, origin):
    interval, budget, ttl = JOBS[job]
    return {
        "origin": c.LAB,
        "product": [11, "LEAD-B"],
        "until": origin // 1000 + 250,
        "interval": interval,
        "budget": budget,
        "ttl": ttl,
    }


def run(folder, job, cmd, *args, config=None):
    out = subprocess.check_output(
        [sys.executable, "-I", "-B", counter_kit.ZIP, cmd, folder / job, *args],
        cwd=folder,
        input=c.compact(config),
        timeout=150,
    )
    return [json.loads(v) for v in out.splitlines()]


def identify(raw):
    kind, value, fp = c.hint(raw, lab.PRODUCT, "auto")
    return [digest(raw), len(raw), kind, value, fp]


def page_server(folder, shop, log, pool):
    lock = Lock()
    cache = {}

    def render(job):
        started = now()
        page = shop(("insert", 11, folder / job))["html"].encode()
        ended = now()
        pieces = BLOCK.findall(page)
        require(len(pieces) <= 1)
        base = BLOCK.sub(b"", page)
        return (
            page,
            base,
            {
                "start": started,
                "end": ended,
                "page": identify(page),
                "base": identify(base),
                "block": pieces[0].decode() if pieces else None,
            },
        )

    def pages(path):
        arm = path.split("/")[2]
        mode, period = ARMS[arm]
        require(path == f"/product/{arm}/")
        at = now()
        t = round((at - log["origin"]) / (period * 1000)) * period
        require(0 <= at - log["origin"] - t * 1000 < 2000)
        with lock:
            if t not in cache:
                work = {job: pool.submit(render, job) for job in JOBS}
                rendered = {job: r.result() for job, r in work.items()}
                plain = rendered["fast"][1]
                # Dynamic quantity IDs differ per request. Use the *same bytes*
                # beneath all highlights so no unrelated page edits differ.
                marker = rendered["fast"][2]["block"]
                require(marker)
                prefix, suffix = rendered["fast"][0].split(marker.encode())
                require(prefix + suffix == plain)
                rows = {job: v[2] for job, v in rendered.items()}
                choices = {
                    job: prefix + (r["block"] or "").encode() + suffix
                    for job, r in rows.items()
                }
                choices["native"] = plain
                choices["ample"] = choices["direct"] = (
                    prefix + f"<p>조회 {t}초</p>".encode() + suffix
                )
                cache[t] = choices
                log["pages"][str(t)] = {
                    "jobs": rows,
                    "served": {k: identify(v) for k, v in choices.items()},
                    "ready": now(),
                }
            return cache[t][mode]

    return pages


def measure(*, short=False):
    steps = SHORT if short else STEPS
    for mod in (clock_kit, counter_kit):
        require(mod.package() == mod.ZIP.read_bytes())
    x = lab.x
    x.PANEL["clock_exact"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,000원")
    x.PANEL["clock_wrong"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,001원")
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")))
        shop = stack.enter_context(woo.fixture())
        for phase in ("before", "sale", "shipping"):
            base = shop(phase)["items"]["11"]
        require(base["total"] == 100000)
        log = {
            "agent": digest(clock_kit.package()),
            "counter": digest(counter_kit.package()),
            "changes": [],
            "pages": {},
            "jobs": {},
        }
        printers = stack.enter_context(ThreadPoolExecutor(3))
        _, network = stack.enter_context(
            lab.server(folder, shop, pages=page_server(folder, shop, log, printers))
        )
        screens = [stack.enter_context(x.desktop()) for _ in ARMS]
        pool = stack.enter_context(ThreadPoolExecutor(len(ARMS) + 5))
        list(pool.map(lambda screen: screen.calibrate(prefix="clock_"), screens))
        log["calibration"] = [
            {v: k for k, v in screen.templates.items()} for screen in screens
        ]

        def update(active):
            began = now()
            flag = shop("packing:on" if active else "packing:off")
            applied = now()
            quote = shop("cart:11")
            confirmed = now()
            require(flag["fee"] == quote["fee"] == (2200 if active else 0))
            log["changes"].append(
                {
                    "began": began,
                    "applied": applied,
                    "confirmed": confirmed,
                    "actual": quote,
                }
            )
            print("fee", quote["fee"], "confirmed", confirmed, flush=True)

        update(True)
        origin = log["origin"] = now() + 7600
        for job in JOBS:
            require(
                run(folder, job, "start", "--guest-cart", config=seller(job, origin))
                == [{"active": True}]
            )
        log["starts"] = {
            a: lab.invoke(folder, a, "start", policy(a, origin)) for a in ARMS
        }
        signals = [[] for _ in screens]

        def watch():
            wall, mono = now(), x.ms()
            while now() < origin + LIMIT:
                lab.observe(screens, signals, origin)
                time.sleep(0.022)
            lab.check_drift(wall, mono)

        watcher = pool.submit(watch)
        jobs = {
            j: pool.submit(
                run,
                folder,
                j,
                "follow",
                "--count",
                str(JOBS[j][1]),
                "--begin-ms",
                str(origin - 4000),
                "--lab",
                *network,
            )
            for j in ("fast", "slow")
        }
        scheduled = {
            a: pool.submit(
                lab.lane, folder, a, network, s, origin, attempts=120 // ARMS[a][1] + 1
            )
            for a, s in zip(ARMS, screens, strict=True)
        }
        wait(origin - 4000)

        def refresh():
            (row,) = run(folder, "change", "tick", "--lab", *network)
            log["jobs"].setdefault("change", []).append(row)
            print("refresh", row["quote"]["values"], row["saved"] - origin, flush=True)

        refresh()
        for i, t in enumerate(steps[1:], 1):
            wait(origin + t * 1000)
            update(i % 2 == 0)
            refresh()
        # The last publication can occur well after a short sale ends.
        timeout = max(30, (origin + LIMIT - now()) / 1000 + 10)
        log["jobs"].update({j: w.result(timeout=timeout) for j, w in jobs.items()})
        log["lanes"] = {a: w.result(timeout=30) for a, w in scheduled.items()}
        watcher.result(timeout=30)
        log["screens"] = [lab.encode(v) for v in signals]
        log["stops"] = {a: lab.invoke(folder, a, "stop") for a in ARMS}
        for job in JOBS:
            require(run(folder, job, "stop") == [{"stopped": True}])
            require(
                not BLOCK.search(shop(("insert", 11, folder / job))["html"].encode())
            )
        log["withdrawn"] = list(JOBS)
    log["orders"] = 0
    (SHORT_RAW if short else RAW).write_bytes(c.compact(log) + b"\n")
    return log


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    cli.add_argument("--short", action="store_true")
    args = cli.parse_args()
    if args.measure:
        record = measure(short=args.short)
        print(
            SHORT_RAW if args.short else RAW,
            [
                (k, row["status"], len(row["ticks"]))
                for k, row in record["lanes"].items()
            ],
        )
    else:
        from .counter_check import verify

        print(
            json.dumps(
                verify(
                    json.loads((SHORT_OUT if args.short else OUT).read_bytes()),
                    short=args.short,
                ),
                indent=1,
            )
        )
