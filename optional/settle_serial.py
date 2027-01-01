"""Pause real Select/Sprint guest responses before or after the Settle final snapshot."""

import argparse
import hashlib
import json
import os
import select
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from optional.woo import scarcity as lab
from tools.sale_times import require

REPORT = lab.REPORT.with_name("settle-serial.json")
ROLE = "if ($role==='settle_serial') {require __DIR__.'/settle_serial.php'; exit(1);}\n"
CASES = ("idle", "same", "same_tick", "missing", "fixed", "tick", "cache", "late")
PLUGIN = lab.runtime.ROOT / "woocommerce/offerwatch-settle/offerwatch-settle.php"


def measure():
    rows = []
    sessions = set()
    digest = hashlib.sha256(PLUGIN.read_bytes()).hexdigest()
    with (
        patch.object(lab, "ROLE", lab.ROLE + ROLE),
        patch.object(
            lab, "ENTRY", lab.ENTRY + lab.ENTRY.replace("scarcity", "settle_serial")
        ),
        lab.shop() as ask,
        ThreadPoolExecutor(1) as pool,
        tempfile.TemporaryDirectory(prefix="ow-serial-", dir="/tmp") as tmp,
    ):
        versions = ask("versions")
        require(ask("settle_serial", op="start") == {"id": 10})
        for name in ("ready", "go"):
            os.mkfifo(Path(tmp) / name, mode=0o600)
        ready = os.open(Path(tmp) / "ready", os.O_RDWR)
        go = os.open(Path(tmp) / "go", os.O_RDWR)

        def get(key, source="sql", **kwargs):
            answer = ask(
                "settle_serial",
                op="rest",
                path="cart",
                key=key,
                source=source,
                **kwargs,
            )
            require(answer["key"])
            return answer["trace"], answer["key"]

        try:
            for i, case in enumerate(CASES):
                rev = 101 + i * 2
                init = ask("settle_serial", op="edit", values=[rev, 0])
                cart, keys = lab.cart(ask, None, lab.ms())
                require(cart["seen"]["valid"] and all(keys) and keys[0] not in sessions)
                sessions.add(keys[0])
                source = case if case in ("cache", "missing") else "sql"
                waiting = pool.submit(
                    get, keys[-1], source, dir=tmp, seq=i, late=case == "late"
                )
                if not select.select([ready], [], [], 5)[0]:
                    waiting.result(5)
                    raise RuntimeError("Missed synchronization point")
                token = os.read(ready, 64)
                require(token == f"{i}\n".encode())
                woke = time.monotonic_ns()
                state = [
                    rev + (case not in ("same", "fixed")),
                    0 if case in ("same", "same_tick") else 2200,
                ]
                edit = ask(
                    "settle_serial", op="edit", values=None if case == "idle" else state
                )
                release = time.monotonic_ns()
                require(os.write(go, token) == len(token))
                trace, key = waiting.result(5)
                fresh, _ = get(key)
                rows.append(
                    {
                        "case": case,
                        "init": init,
                        "woke": woke,
                        "edit": edit,
                        "release": release,
                        "trace": trace,
                        "fresh": fresh,
                    }
                )
                print(case, trace["body"], fresh["body"], flush=True)
            inventory = ask("scarcity", op="inventory")
        finally:
            os.close(ready)
            os.close(go)
    require(hashlib.sha256(PLUGIN.read_bytes()).hexdigest() == digest)
    return {
        "versions": versions,
        "plugin": digest,
        "sessions": len(sessions),
        "rows": rows,
        "inventory": {
            k: inventory[k] for k in ("units", "orders", "held", "reservations")
        },
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true", required=True)
    cli.parse_args()
    REPORT.write_text(json.dumps(measure(), separators=(",", ":")) + "\n")
