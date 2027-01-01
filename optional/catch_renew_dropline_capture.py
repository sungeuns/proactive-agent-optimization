"""An independently timed Woo writer, parallel quote workers and a live Chromium client."""

import json
import random
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

from . import catch_renew_dropline_woo as woo

ROOT = woo.ROOT
HERE = ROOT / "artifacts/ow-dropline"
JS = Path(__file__).with_name("catch_renew_dropline_screen.cjs").resolve()
LIB = ROOT / "tools/offerwatch_renew_dropline.js"
PLAN = ROOT / "research/catch-renew-dropline-plan.ko.md"
CAP = 110000
PERIOD = 3600
OMIT = 3


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def sources():
    return woo.sources() | {
        str(p.relative_to(ROOT)): digest(p)
        for p in (
            JS,
            JS.with_name("catch_renew_dropline_client.js"),
            LIB,
            PLAN,
            Path(__file__).resolve(),
        )
    }


def design():
    waits = [600, 1000, 1700, 3000] * 6
    random.Random(34631).shuffle(waits)
    pairs = []
    at = 0
    for i, wait in enumerate(waits):
        pairs.append((at, (110000, 105000, 100000)[i % 3]))
        at += wait
        if i % 4 == 3:
            pairs.append((at, 95000))
            at += 1300
        pairs.append((at, 120000))
        at += (1100, 1300, 1500)[i % 3]
    return pairs


def stamp():
    return time.time_ns() // 1000000


def capture(schedule=None, period=PERIOD, omit=OMIT):
    before = sources()
    HERE.mkdir(exist_ok=True, parents=True)
    if schedule is None:
        schedule = design()
    with (
        woo.shop() as merchant,
        subprocess.Popen(
            ["node", str(JS)],
            text=True,
            bufsize=1,
            cwd=ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        ) as proc,
        ThreadPoolExecutor(max_workers=8) as pool,
    ):
        lock = threading.Lock()
        frames = []
        quotes = []
        workers = []

        def send(**data):
            with lock:
                proc.stdin.write(json.dumps(data, separators=(",", ":")) + "\n")
                proc.stdin.flush()

        def edit(amount, rev, target):
            start = stamp()
            frame = merchant.edit(amount)
            frames.append(
                {
                    **frame,
                    "rev": rev,
                    "target": target,
                    "start": start,
                    "returned": stamp(),
                }
            )
            return frame

        def quote(task):
            start = stamp()
            value = merchant.quote()
            r = {**task, **value, "start": start, "returned": stamp(), "op": "cart"}
            quotes.append(r)
            send(**r)

        def read():
            row = proc.stdout.readline()
            if not row:
                raise RuntimeError("Browser closed before results")
            return json.loads(row)

        def consume():
            while True:
                r = read()
                if r["op"] == "final":
                    return r
                if r["op"] != "quote":
                    raise RuntimeError("Unexpected channel")
                workers.append(pool.submit(quote, r))

        try:
            send(initial=edit(120000, 0, None), period=period, cap=CAP, omit=omit)
            ready = read()
            if ready["op"] != "ready":
                raise RuntimeError("Failed to subscribe")
            future = pool.submit(consume)
            anchor = stamp() + 250
            mono = time.monotonic() + 0.25
            print(
                "Clock armed",
                len(schedule),
                "edits",
                schedule[-1][0],
                "ms",
                file=sys.stderr,
                flush=True,
            )
            for rev, (offset, amount) in enumerate(schedule, 1):
                time.sleep(max(0, mono + offset / 1000 - time.monotonic()))
                frame = edit(amount, rev, anchor + offset)
                send(op="save", rev=rev, amount=frame["amount"], html=frame["html"])
                if future.done():
                    future.result()
                for t in workers:
                    if t.done():
                        t.result()
            time.sleep(0.65)
            send(op="finish")
            raw = future.result(timeout=15)
            send(op="close")
            proc.stdin.close()
            for t in workers:
                t.result(timeout=5)
            if proc.wait(timeout=8) != 0:
                raise RuntimeError("Browser failed")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
    if sources() != before or raw["clock"] != ready["clock"] or raw["errors"]:
        raise RuntimeError("Inconsistent capture", raw.get("errors"))
    return {
        **raw,
        "anchor": anchor,
        "cap": CAP,
        "period": period,
        "omit": omit,
        "frames": frames,
        "quotes": sorted(quotes, key=lambda q: q["id"]),
        "sources": before,
    }


def keep(data):
    raw = (
        json.dumps(
            data, ensure_ascii=True, sort_keys=True, separators=(",", ":")
        ).encode()
        + b"\n"
    )
    out = HERE / ("raw-" + sha256(raw).hexdigest() + ".json")
    with out.open("xb") as f:
        f.write(raw)
    print(out.name, len(data["checks"]), len(data["quotes"]), flush=True)


if __name__ == "__main__":
    if sys.argv[1:] != ["--live"]:
        raise SystemExit("explicit --live required")
    keep(capture())
