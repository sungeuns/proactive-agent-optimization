"""Observe a real-time sale after a browser cache fill on a disposable store."""

import argparse
import hashlib
import json
import secrets
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from optional.native_trials import publish

from .blind import ms, truth
from .fresh_buyer import KEYS
from .fresh_origin import browser, process, rpc
from .probe import ROOT, guest, seed, tick
from .reader import CEILING, SKU, price_of
from .screen import Session

BUYER = [sys.executable, "-B", "-m", "optional.woo.fresh_buyer"]
CASES = ("prompt", "delayed", "shipping")
POLL_COUNT = 36


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def snapshot(ask, read, bodies, index):
    before = ms()
    source = ask("discovery", op="snapshot")
    after = ms()
    found, requests = read(source, index)
    reference = {}
    for mode in ("html", "markup"):
        value = source[mode]
        reference[mode] = digest(value)
        bodies[reference[mode]] = value
    observed = {}
    for key, result in found.items():
        evidence = digest(result["body"])
        if evidence not in bodies:
            raise ValueError("Unrecognized browser content")
        observed[key] = [result["from"], result["to"], evidence]
    return {
        "tick": index,
        "from": before,
        "to": after,
        "modified": source["modified"],
        "source": reference,
        "http": requests,
        "browser": observed,
    }, {k: v["body"] for k, v in found.items()}


def jobs(ask, first, end, late):
    log = []
    for op, due in (("start", (end if late else first) + 2), ("end", end + 4)):
        tick(due)
        before = ms()
        ask("discovery", op=op)
        log.append([op, before, ms()])
    return log


def cart(ask, product):
    start = ms()
    value = guest(ask, product)
    return value, [start, ms(), price_of(value), value["shipping"], value["discount"]]


def follow(row, docs, buyer, pool, ask, product, screens):
    group = rpc(buyer, docs)
    futures = {k: pool.submit(cart, ask, product) for k in group["wanted"]}
    outcomes = {k: task.result() for k, task in futures.items()}
    receipts = rpc(buyer, {k: o[0] for k, o in outcomes.items()})
    row.update(
        prices=group["prices"],
        carts={k: o[1] for k, o in outcomes.items()},
        receipts=receipts,
    )
    for key, value in receipts.items():
        if (
            value["sku"] != SKU
            or value["total"] != 90000
            or outcomes[key][1][2] != 90000
            or screens.sent[key] is not None
        ):
            raise ValueError("Duplicate or unsupported receipt")
        screens.sent[key] = ms() - screens.origin
        screens.screens[KEYS.index(key)].send("woo_exact", timeout=750)


def trial(case):
    from .runtime import store

    with (
        store() as ask,
        TemporaryDirectory(prefix="ow-fresh-") as folder,
        browser() as (version, read),
        ExitStack() as stack,
        ThreadPoolExecutor(max_workers=10) as pool,
    ):
        product = seed(ask)
        screens = Session(stack)
        versions = ask("versions")
        bodies = {}
        warm, _ = snapshot(ask, read, bodies, -1)
        _, initial = cart(ask, product)
        subprocess.run(
            [*BUYER, folder, str(initial[2])], cwd=ROOT, check=True, timeout=15
        )
        enrolled = ms()
        buyer = stack.enter_context(process([*BUYER, folder]))
        if json.loads(buyer.stdout.readline()) != {"ready": True}:
            raise RuntimeError("No restarted reader")
        ready = ms()
        origin = ready // 1000 + 4
        first = origin + 9 + secrets.randbelow(5)
        end = first + 14
        price = 99999 if case == "shipping" else 100000
        selected = ms()
        plan = ask("discovery", op="schedule", first=first, end=end, price=price)
        if plan != {"alarm": first, "end": end}:
            raise ValueError("Merchant schedule changed")
        saved = ms()
        screens.start(origin, KEYS, coverage_ms=POLL_COUNT * 1000)
        actions = pool.submit(jobs, ask, first, end, case == "delayed")
        audits = pool.submit(truth, ask, product, plan, origin * 1000)
        print(
            case, "ready, opening", first - origin, "closing", end - origin, flush=True
        )
        rows = []
        for i in range(POLL_COUNT):
            tick(origin + i + 0.12)
            row, contents = snapshot(ask, read, bodies, i)
            follow(row, contents, buyer, pool, ask, product, screens)
            rows.append(row)
            if i % 12 == 11:
                print(case, len(rows), "polls", flush=True)
        audit = audits.result()
        traces = screens.finish(
            start=(first - origin) * 1000,
            end=(end - origin) * 1000,
            eligible=audit["live"]["total"] <= CEILING,
        )
        return {
            "case": case,
            "versions": versions,
            "chrome": version,
            "initial": initial,
            "warm": warm,
            "enrolled": enrolled,
            "ready": ready,
            "selected": selected,
            "saved": saved,
            "origin": origin,
            "first": first,
            "end": end,
            "audit": audit,
            "actions": actions.result(),
            "bodies": bodies,
            "rows": rows,
            "screens": traces,
            "orders": ask("orders")["count"],
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="New directory for this collection")
    args = parser.parse_args()
    args.folder.mkdir(parents=True)
    for case in CASES:
        path = args.folder / f"{case}.json"
        report = trial(case)
        publish(
            path,
            (json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n").encode(),
        )
        print(
            case,
            {k: t["score"]["outcome"] for k, t in report["screens"].items()},
            flush=True,
        )
