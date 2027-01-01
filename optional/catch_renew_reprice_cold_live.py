"""Measure the first and second notification on otherwise untouched displays."""

import json
import os
import socket
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path

from . import native_display as nd

ROOT = Path(__file__).resolve().parents[1]
FILES = [
    "optional/native_display.py",
    "optional/catch_renew_reprice_cold.sh",
    "optional/catch_renew_reprice_cold_live.py",
    "research/catch-renew-reprice-cold-plan.ko.md",
]
BLANK = "66e3bd7aa2a796d2f38a8241ced173341badb4ace80eb63ce2689bf59b6bf468"
TARGET = "a5ff777a19203645db8132abcf6648e70d717e9003ca572bf1219b7b07fd39f0"
NS = time.monotonic_ns
MS = 10**6


def sources():
    return {f: sha256((ROOT / f).read_bytes()).hexdigest() for f in FILES}


def wait(t):
    while (remaining := t - NS()) > 0:
        time.sleep(remaining / 1e9)


def send(desk, start, delay, dynamic):
    wait(start + delay * MS)
    at = NS() - start
    timeout = 3680 - (at + MS - 1) // MS if dynamic else 1190
    ref = desk.send("RP-01", timeout) if timeout > 0 else None
    return [dynamic, at, timeout, ref, NS() - start]


def trial(screens, pool, batch, rep):
    delay = [300, 1100][batch % 2]
    for d in screens:
        for _ in range(120):
            if d.snapshot() == BLANK:
                break
            time.sleep(0.025)
        nd.must(d.snapshot() == BLANK, "Display not ready")
    start = NS() + 100 * MS
    tasks = [
        pool.submit(send, d, start, delay, bool((i + rep + batch // 2) % 2))
        for i, d in enumerate(screens)
    ]
    frames = []
    for j in range(170):
        wait(start + 25 * j * MS)
        frame = []
        for d in screens:
            at = NS() - start
            digest = d.snapshot()
            frame.append([at, {BLANK: 0, TARGET: 1}.get(digest, digest), NS() - start])
        frames.append(frame)
    return {
        "start": start,
        "delay": delay,
        "calls": [t.result() for t in tasks],
        "frames": frames,
    }


def main():
    nd.must(
        socket.if_nameindex() == [(1, "lo")]
        and not Path("/home").exists()
        and ROOT == Path("/lab"),
        "Only run in private lab",
    )
    os.umask(0o077)
    nd.PANEL["RP-01"] = ("OfferWatch   /   RP-01", "배송비 포함 100,000원")
    runs = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for batch in range(8):
            with ExitStack() as stack:
                ds = [stack.enter_context(nd.desktop()) for _ in range(4)]
                for rep in (0, 1):
                    runs.append(trial(ds, pool, batch, rep))
            print("completed", batch + 1, file=sys.stderr, flush=True)
    print(
        json.dumps(
            {"blank": BLANK, "target": TARGET, "runs": runs}, separators=(",", ":")
        )
    )


if __name__ == "__main__":
    main()
