"""Blind watch comparison. The seller creates a new sale only after all enrollments."""

import argparse
import json
import queue
import secrets
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from .buyer import CADENCE, SECONDS
from .probe import ROOT, guest, seed, tick
from .reader import CEILING, MODES, POLLS, PUSH, SKU, hint, price_of
from .screen import Session

OUTPUT = ROOT / "results/woo-blind.json"
CASES = ("prompt", "delayed", "shipping")
COMMAND = [sys.executable, "-B", "-m", "optional.woo.buyer"]


def ms():
    return time.time_ns() // 1000000


def enroll(ask, product, folder):
    folder.mkdir()
    amount = price_of(guest(ask, product))
    if amount != 140000:
        raise ValueError("Unexpected starting amount")
    subprocess.run(
        [*COMMAND, folder, "enroll", str(amount)], cwd=ROOT, check=True, timeout=10
    )
    return ms()


def channel(ask, product, folder, mode, origin, incoming, output):
    trail = {"reads": [], "carts": [], "receipt": None, "ready": None}
    child = subprocess.Popen(
        [*COMMAND, folder, mode],
        cwd=ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    zero = origin * 1000
    try:
        for _ in range(24):
            req = json.loads(child.stdout.readline())
            op = req["op"]
            started = ms() - zero
            if req == {"op": "ready"} and trail["ready"] is None:
                trail["ready"] = started
                reply = origin
            elif req == {"op": "read"} and mode in POLLS:
                reply = ask("discovery", op=mode)
                value = hint(mode, reply)
                trail["reads"].append([started, ms() - zero, value])
            elif req == {"op": "wait"} and mode in PUSH:
                try:
                    reply = incoming.get(timeout=max(0, origin + SECONDS - time.time()))
                except queue.Empty:
                    reply = None
                if reply is not None:
                    trail["reads"].append([started, ms() - zero, hint(mode, reply)])
            elif req == {"op": "guest"}:
                reply = guest(ask, product)
                trail["carts"].append([started, ms() - zero, price_of(reply)])
            elif op == "done" and set(req) == {"op", "receipt"}:
                receipt = req["receipt"]
                if receipt:
                    if (
                        receipt["sku"] != SKU
                        or not trail["carts"]
                        or receipt["total"] != trail["carts"][-1][2]
                        or receipt["total"] != 90000
                    ):
                        raise RuntimeError("Unsupported receipt")
                    trail["receipt"] = {
                        "ms": ms() - zero,
                        "second": receipt["received"] - origin,
                        "total": receipt["total"],
                    }
                    output.put((mode, trail["receipt"]["ms"]))
                if child.wait(timeout=3):
                    raise RuntimeError("Buyer exit failed")
                return trail
            else:
                raise RuntimeError("Unexpected buyer request")
            child.stdin.write(json.dumps(reply) + "\n")
            child.stdin.flush()
        raise RuntimeError("Unexpected buyer loop")
    finally:
        child.stdin.close()
        child.stdout.close()
        if child.poll() is None:
            child.kill()
            child.wait(timeout=5)


def seller(ask, plan, events, zero, delayed):
    first, end = plan["alarm"], plan["end"]
    log = {}
    tick(first)
    signal = ask("discovery", op="due", alarm=first)
    log["timer"] = ms() - zero
    if signal:
        events["timer"].put(signal)
    tick(end + 2 if delayed else first + 2)
    action = ask("discovery", op="start")
    log["action"] = ms() - zero
    if action:
        events["action"].put(action)
    tick(end + 4)
    ask("discovery", op="end")
    log["closed"] = ms() - zero
    return log


def truth(ask, product, plan, zero):
    readings = {}
    for name, t in (
        ("before", plan["alarm"] - 3),
        ("live", plan["alarm"] + 1),
        ("late", plan["end"] - 3),
        ("after", plan["end"] + 1),
    ):
        tick(t)
        at = ms() - zero
        q = guest(ask, product)
        readings[name] = {
            "from": at,
            "to": ms() - zero,
            "total": price_of(q),
            "shipping": q["shipping"],
            "discount": q["discount"],
        }
    return readings


def trial(case):
    from .runtime import store

    with (
        store() as ask,
        TemporaryDirectory(prefix="ow-blind-") as folder,
        ExitStack() as stack,
    ):
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=12))
        product = seed(ask)
        versions = ask("versions")
        displays = Session(stack)
        dirs = {m: Path(folder) / m for m in MODES}
        setup = {m: pool.submit(enroll, ask, product, dirs[m]) for m in MODES}
        last = max(x.result() for x in setup.values())
        chosen = ms()
        origin = chosen // 1000 + 3
        first = origin + 9 + secrets.randbelow(5)
        end = first + 14
        zero = origin * 1000
        price = 99999 if case == "shipping" else 100000
        plan = ask("discovery", op="schedule", first=first, end=end, price=price)
        if plan != {"alarm": first, "end": end}:
            raise ValueError("Unexpected alarm")
        events = {m: queue.Queue() for m in MODES}
        visible = queue.Queue()
        displays.start(origin, MODES, coverage_ms=SECONDS * 1000)
        tasks = {
            m: pool.submit(
                channel, ask, product, dirs[m], m, origin, events[m], visible
            )
            for m in MODES
        }
        actions = pool.submit(seller, ask, plan, events, zero, case == "delayed")
        audits = pool.submit(truth, ask, product, plan, zero)
        print(case, "started", first - origin, end - origin, flush=True)
        while time.time() < origin + SECONDS + 0.75:
            try:
                mode, at = visible.get(timeout=0.05)
            except queue.Empty:
                continue
            stamp = ms() - zero
            if stamp - at > 500 or displays.sent[mode] is not None:
                raise RuntimeError("Unconfirmed handoff")
            displays.screens[MODES.index(mode)].send("woo_exact", timeout=750)
            displays.sent[mode] = stamp
        rows = {m: v.result(timeout=5) for m, v in tasks.items()}
        evidence = audits.result()
        eligible = evidence["live"]["total"] <= CEILING
        start_ms = (first - origin) * 1000
        end_ms = (end - origin) * 1000
        screen = displays.finish(start=start_ms, end=end_ms, eligible=eligible)
        report = {
            "versions": versions,
            "origin": origin,
            "enrolled": last - zero,
            "selected": chosen - zero,
            "start": start_ms,
            "end": end_ms,
            "cadence": CADENCE,
            "budget": SECONDS,
            "jobs": actions.result(),
            "audit": evidence,
            "trails": rows,
            "screens": screen,
            "orders": ask("orders")["count"],
        }
        print(case, {m: screen[m]["score"]["outcome"] for m in MODES}, flush=True)
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    parser.add_argument("--case", choices=CASES)
    args = parser.parse_args()
    if args.save and args.case:
        parser.error("Save a complete panel only")
    reports = {}
    for case in [args.case] if args.case else CASES:
        reports[case] = trial(case)
        (ROOT / "artifacts/woo" / ("blind-" + case + ".json")).write_text(
            json.dumps(reports[case]), encoding="utf-8"
        )
    text = json.dumps(reports, sort_keys=True, separators=(",", ":")) + "\n"
    if args.save:
        OUTPUT.write_text(text, encoding="utf8")
    else:
        print(text, end="")
