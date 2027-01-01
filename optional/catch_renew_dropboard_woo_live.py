"""Inside bwrap only. Each cart, listing and merchant sample uses its own process."""

import json
import os
import socket
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

from . import catch_renew_clerk_live as lab

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / "tools/offerwatch_renew_dropboard_woo.php"
SKUS = tuple(f"OW-{letter}" for letter in "ABCDEFGH")
STEPS = (
    "timer",
    "A120",
    "A115",
    "A110",
    "A105",
    "A100",
    "A100",
    "A120",
    "A100",
    "timer",
    "B110",
    "B0",
    "B1",
    "B95",
    "C105!",
    "timer",
    "D100!",
    "D120!",
    "timer",
    "E110",
    "E120",
    "E110",
    "F109",
    "F100",
    "G108",
    "G0",
    "G1",
    "Z105",
    "H120",
    "timer",
)


def parse(step):
    x = int(step[1:].rstrip("!"))
    return {
        "sku": "OW-" + step[0],
        "price": x * 1000 if x > 1 else None,
        "qty": x if x <= 1 else None,
    }


def day(i):
    return (date(2026, 1, 1) + timedelta(days=i)).isoformat()


def run(home):
    with lab.store(home) as (ask, call), ThreadPoolExecutor(max_workers=4) as pool:
        (home / "clerk.php").write_bytes(
            (HERE / "catch_renew_dropboard_woo_lab.php").read_bytes()
        )
        doc = {
            "versions": ask("versions"),
            "ids": ask("clerk", op="setup"),
            "frames": [],
        }
        doc["cli"] = call("--version").stdout.decode().strip()
        i = 0
        for step in STEPS:
            write = None if step == "timer" else ask("clerk", op="edit", **parse(step))
            read = None
            if not write or (write["signals"] and not step.endswith("!")):
                start = time.time_ns() // 1000000
                proc = call("eval-file", TOOL, "read", day(i))
                if proc.returncode or not proc.stdout:
                    raise ValueError("Expected WP-CLI sample", proc.stderr[-900:])
                read = {
                    "begin": start,
                    "end": time.time_ns() // 1000000,
                    "csv": proc.stdout.decode(),
                }
                i += 1
            listing = ask("clerk", op="list")
            pending = {
                sku: pool.submit(ask, "clerk", op="cart", sku=sku) for sku in SKUS
            }
            carts = {k: f.result() for k, f in pending.items()}
            doc["frames"].append(
                {
                    "step": step,
                    "write": write,
                    "read": read,
                    "listing": listing,
                    "carts": carts,
                }
            )
            print(step, i, flush=True, file=sys.stderr)
        bad = call("eval-file", TOOL, "read", "2026-02-29")
        doc["badDay"] = [bad.returncode, len(bad.stdout)]
        doc["guards"] = {
            k: ask("clerk", op="guard", bad=k)
            for k in ("fee", "currency", "tax", "shipping", "hidden")
        }
        doc["close"] = ask("clerk", op="close")
        return doc


if __name__ == "__main__":
    if not (
        HERE == Path("/lab/optional")
        and socket.if_nameindex() == [(1, "lo")]
        and not Path("/home").exists()
        and len(sys.argv) == 1
    ):
        raise SystemExit(1)
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(run(Path(tmp)), separators=(",", ":")))
