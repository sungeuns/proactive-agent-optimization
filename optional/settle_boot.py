"""Can WP preload a fee before two perfectly current revision snapshots?"""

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

from optional.settle_serial import PLUGIN, ROLE, lab
from tools.sale_times import require

START = PLUGIN.parents[1] / "offerwatch-settle-start/offerwatch-settle-start.php"
REPORT = lab.REPORT.with_name("settle-boot.json")
FIXED = REPORT.with_name("settle-boot-start.json")
HANDLER = "if ($role==='settle_boot') sb_main($input);\n"
ENTRY = """
if ($role==='settle_boot') {
    $_SERVER['REQUEST_TIME_FLOAT']=microtime(true);
    require __DIR__.'/settle_boot.php';
}
"""
CASES = ("auto", "off", "warm", "idle", "same_tick", "cache", "auto_again")


def measure(fixed):
    rows = []
    sessions = set()
    plugins = [PLUGIN, START] if fixed else [PLUGIN]

    def hashes():
        return {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in plugins}

    digests = hashes()
    with (
        patch.object(lab, "ROLE", lab.ROLE + ROLE + HANDLER),
        patch.object(
            lab,
            "ENTRY",
            lab.ENTRY + lab.ENTRY.replace("scarcity", "settle_boot") + ENTRY,
        ),
        lab.shop() as ask,
        ThreadPoolExecutor(1) as pool,
        tempfile.TemporaryDirectory(prefix="ow-boot-", dir="/tmp") as tmp,
    ):
        versions = ask("versions")
        require(ask("settle_serial", op="start") == {"id": 10})
        for name in ("ready", "go"):
            os.mkfifo(Path(tmp) / name, mode=0o600)
        ready = os.open(Path(tmp) / "ready", os.O_RDWR)
        go = os.open(Path(tmp) / "go", os.O_RDWR)

        def get(key, source="sql", **kwargs):
            answer = ask(
                "settle_boot",
                op="rest",
                path="cart",
                key=key,
                source=source,
                fixed=fixed,
                **kwargs,
            )
            require(answer["key"])
            return answer["trace"], answer["key"]

        try:
            for i, case in enumerate(CASES + (("missing",) if fixed else ())):
                rev = 201 + 2 * i
                auto = case not in ("off", "warm")
                init = ask(
                    "settle_boot", op="edit", rev=rev, fee=0, auto=auto, reset=True
                )
                cart, keys = lab.cart(ask, None, lab.ms())
                require(cart["seen"]["valid"] and all(keys) and keys[0] not in sessions)
                sessions.add(keys[0])
                source = case if case in ("cache", "missing") else "sql"
                waiting = pool.submit(
                    get, keys[-1], source, dir=tmp, seq=i, warm=case == "warm"
                )
                if not select.select([ready], [], [], 5)[0]:
                    waiting.result(5)
                    raise RuntimeError("Boot synchronization failed")
                frame = os.read(ready, 64)
                require(frame == f"{i}\n".encode())
                woke = time.monotonic_ns()
                edit = ask(
                    "settle_boot",
                    op="edit",
                    rev=0 if case == "idle" else rev + 1,
                    fee=0 if case in ("idle", "same_tick") else 2200,
                    auto=auto,
                )
                release = time.monotonic_ns()
                require(os.write(go, frame) == len(frame))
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
                print(case, trace["initial"], trace["body"], fresh["body"], flush=True)
            inventory = ask("scarcity", op="inventory")
        finally:
            os.close(ready)
            os.close(go)
    require(hashes() == digests)
    return {
        "versions": versions,
        "plugins": digests,
        "sessions": len(sessions),
        "rows": rows,
        "inventory": {
            k: inventory[k] for k in ("units", "orders", "held", "reservations")
        },
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true", required=True)
    cli.add_argument("--fixed", action="store_true")
    fixed = cli.parse_args().fixed
    (FIXED if fixed else REPORT).write_text(
        json.dumps(measure(fixed), separators=(",", ":")) + "\n"
    )
