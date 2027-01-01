"""Let an isolated OpenClaw condition request a fresh disposable guest cart."""

import argparse
import errno
import json
import os
import secrets
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from .probe import ROOT, guest, seed
from .reader import hint, price_of

FIRST = ROOT / "results/woo-live.json"
REPORT = ROOT / "results/woo-live-audit.json"


def clock():
    return time.time_ns() // 1000000


def summarize(rows, events, gateway):
    if len(rows) != 3 or len(events) != 3:
        raise ValueError("Missing observation")
    first, second, third = rows
    start, free, end = events
    if not (
        first["to"]
        < start
        <= second["from"]
        <= second["to"]
        < free
        <= third["from"]
        <= third["to"]
        < end
    ):
        raise ValueError("Unconfirmed observation order")
    if [row["total"] for row in rows] != [140000, 105000, 90000]:
        raise ValueError("Unexpected guest prices")
    if [row["item"] for row in rows] != [150000, 100000, 100000]:
        raise ValueError("Unexpected item prices")
    if [row["shipping"] for row in rows] != [0, 15000, 0] or any(
        row["discount"] != 10000 for row in rows
    ):
        raise ValueError("Unexpected shipping or discount")
    if any(r["item"] + r["shipping"] - r["discount"] != r["total"] for r in rows):
        raise ValueError("Product and guest total disagree")
    if (
        gateway.get("states") != [r["total"] for r in rows]
        or gateway.get("counts") != [0, 0, 1]
        or gateway.get("calls") != [True]
        or type(gateway.get("called_ms")) is not int
        or not third["to"] <= gateway["called_ms"] < end
    ):
        raise ValueError("No matching timely local provider request")
    origin = first["from"]
    relative = [r | {"from": r["from"] - origin, "to": r["to"] - origin} for r in rows]
    return {
        "origin_ms": origin,
        "interval_seconds": 30,
        "observations": relative,
        "sale_ms": start - origin,
        "free_shipping_ms": free - origin,
        "end_ms": end - origin,
        "provider_ms": gateway["called_ms"] - origin,
        "provider_counts": gateway["counts"],
        "trigger_states": gateway["states"],
        "provider": "local deterministic stub",
        "delivery": False,
        "model_schema": "prices__quote",
        "provider_tool_calls": 0,
    }


def run():
    from .runtime import store
    from .trigger_replay import sandbox

    with store() as ask, TemporaryDirectory(prefix="ow-source-") as name:
        product = seed(ask)
        ask("terms", before_coupon=False)
        versions = ask("versions")
        path = Path(name) / "amount"
        os.mkfifo(path, 0o600)
        rows = []
        events = []
        changed = False
        cutoff = time.monotonic() + 245
        with subprocess.Popen(
            sandbox(source=Path(name)), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE
        ) as proc:
            try:
                while proc.poll() is None:
                    if time.monotonic() > cutoff:
                        raise TimeoutError("Live condition did not finish")
                    if events and not changed and clock() >= events[1]:
                        ask("terms", before_coupon=True)
                        events[1] = clock()
                        changed = True
                    try:
                        fd = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
                    except OSError as exc:
                        if exc.errno != errno.ENXIO:
                            raise
                        time.sleep(0.025)
                        continue
                    with os.fdopen(fd, "wb") as out:
                        if len(rows) >= 3:
                            raise RuntimeError("Extra cart read")
                        began = clock()
                        amount = hint("list", ask("discovery", op="list"))
                        q = guest(ask, product)
                        finished = clock()
                        total = price_of(q)
                        if total is None:
                            raise RuntimeError("No guest quote")
                        row = {
                            "from": began,
                            "to": finished,
                            "total": total,
                            "shipping": q["shipping"],
                            "discount": q["discount"],
                            "item": amount,
                        }
                        rows.append(row)
                        out.write(json.dumps(total).encode())
                    print("cart", len(rows), total, flush=True)
                    if len(rows) == 1:
                        start = int(time.time()) + 8 + secrets.randbelow(6)
                        end = start + 70
                        ask(
                            "discovery",
                            op="schedule",
                            first=start,
                            end=end,
                            price=100000,
                        )
                        events = [start * 1000, finished + 45000, end * 1000]
                    time.sleep(0.2)
                if proc.returncode:
                    raise RuntimeError("Isolated condition failed")
                gateway = json.loads(proc.stdout.read())
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=3)
        result = summarize(rows, events, gateway)
        count = ask("orders")["count"]
        if count:
            raise RuntimeError("Unexpected order")
        return result | {"versions": versions, "orders": count}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    text = json.dumps(run(), sort_keys=True, indent=2) + "\n"
    if args.save:
        REPORT.write_text(text, encoding="utf8")
    print(text, end="")
