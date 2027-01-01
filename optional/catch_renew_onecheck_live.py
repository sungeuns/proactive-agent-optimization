"""Separate PHP cart calls and calibrated virtual displays for 12 clients."""

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import ExitStack
from itertools import product
from threading import Event
from unittest.mock import patch

from tools import offerwatch_renew_onecheck_offer as offer

from . import catch_renew_clock_cases as prices
from . import catch_renew_rechecktime_live as old
from .catch_renew_wave_live import MS, NS, need, query, sleep_until, stamp

WORKERS = 12
METHODS = ("all", "late", "sku", "revision", "event")
FORMATS = ("html", "json")
EVENTS = ("H7", "H7", "K2", "M3")


def launch(ctx, stack):
    group = []
    for _ in range(WORKERS):
        p = subprocess.Popen(
            [sys.executable, "-B", "-S", "-m", "optional.catch_renew_onecheck_worker"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        stack.enter_context(p)
        stack.callback(p.terminate)
        p.stdin.write(json.dumps(ctx[2:4]).encode() + b"\n")
        p.stdin.flush()
        group.append(p)
    for p in group:
        need(p.stdout.readline() == b"ready\n")
    return group


def capture(start, desks, stop):
    frames = []
    for i in range(330):
        sleep_until(start + i * 25 * MS)
        frames.append([[NS(), s.state()] for s in desks])
        if stop.is_set():
            break
    return frames


def trial(page, idx, sku, fmt, method, prior, pool, group, desks, root):
    key = EVENTS[idx]
    item = page["catalog"][sku]
    raw = offer.encode(prices.document(item, fmt, True), fmt, key)
    end = item["until"]
    when = stamp()
    row = {
        "sku": sku,
        "state": "revoked" if sku == "OW-G" else "active",
        "cost": 1000,
        "hint": {"reviewAt": when},
        "receivedAt": when,
        "until": end,
    }
    file = root / "registered.json"
    file.write_text(json.dumps({"format": "OfferWatch-Recheck-1", "watches": [row]}))
    record = {"row": row, "format": fmt, "raw": raw, "method": method}
    db = root / (method + "-" + fmt + ".sqlite")
    need(all(s.state() == "blank" for s in desks))
    start = NS() + 125 * MS
    packet = {
        "start": start,
        "file": str(file),
        "db": str(db),
        "event": key,
        "revision": idx + 1,
        "sku": sku,
        "until": end,
        "previous": prior,
        "format": fmt,
        "raw": raw,
        "method": method,
    }
    stop = Event()
    images = pool.submit(capture, start, desks, stop)
    results = [None] * WORKERS
    for p in group:
        p.stdin.write(json.dumps(packet).encode() + b"\n")
        p.stdin.flush()
    try:
        outgoing = {pool.submit(p.stdout.readline): i for i, p in enumerate(group)}
        for fut in as_completed(outgoing, timeout=10):
            i = outgoing[fut]
            res = json.loads(fut.result())
            results[i] = res
            if res["result"] == "won":
                before = NS()
                tag = desks[i].send(sku, 745)
                res["issue"] = [before, NS(), tag]
        last = NS()
        if any("issue" in r for r in results):
            sleep_until(last + 870 * MS)
        else:
            sleep_until(last + 100 * MS)
    finally:
        stop.set()
    frames = images.result()
    need(stamp() < end and all(s.state() == "blank" for s in desks))
    record.update(start=start, last=last, results=results, frames=frames)
    print(
        idx,
        sku,
        fmt,
        method,
        (last - start) // MS,
        sum("cart" in r for r in results),
        sum("issue" in r for r in results),
        file=sys.stderr,
        flush=True,
    )
    return record


def run(ctx, desks, root, rep):
    ask = ctx[0]
    settings = {
        "rates": {"04524": 4000, "63122": 4001},
        "out": None,
        "reserve": None,
        "extra": "",
        "prices": dict.fromkeys(prices.SKUS, 97000),
    }
    setup = ask("shelf", op="change", **settings)
    before = [query(ctx, "cart", [k])[0] for k in prices.SKUS]
    prior = {c["result"]["sku"]: c["result"]["total"] for c in before}
    stages = []
    with ThreadPoolExecutor(max_workers=14) as pool, ExitStack() as stack:
        group = launch(ctx, stack)
        for idx in range(4):
            settings["prices"] = dict.fromkeys(prices.SKUS, 96000)
            if idx == 3:
                settings.update(extra="OW-F", reserve="OW-C")
            page = ask(
                "shelf", op="clock", ends=dict.fromkeys(prices.SKUS, 30), **settings
            )
            arms = (
                list(product(["OW-A"], FORMATS, METHODS))
                if idx < 3
                else list(product(["OW-C", "OW-F", "OW-G"], FORMATS, ["event"]))
            )
            arms = arms[idx:] + arms[:idx]
            results = []
            for k, fmt, method in arms[:: -1 if rep else 1]:
                results.append(
                    trial(page, idx, k, fmt, method, prior[k], pool, group, desks, root)
                )
            stages.append({"sale": page, "records": results})
    return {"setup": setup, "baseline": before, "stages": stages}


if __name__ == "__main__":
    with (
        patch.object(old.base, "study", old.study),
        patch.object(old.d, "LANES", range(WORKERS)),
        patch.object(old, "run", run),
    ):
        old.base.main(sys.argv[1])
