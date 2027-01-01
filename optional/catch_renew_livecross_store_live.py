"""A guarded offline shop per installation. Each cart has a fresh anonymous context."""

import json
import os
import socket
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path
from unittest.mock import patch

from .catch_renew_livecross_store_cases import CASES, IDS, ZONES
from .woo import runtime

HERE = Path(__file__).resolve().parent
clock = time.monotonic_ns


def prepare(home):
    existing = runtime.HERE
    marker = "if ($role==='store_return')"
    bootstrap = (existing / "bootstrap.php").read_text()
    if bootstrap.count(marker) != 1:
        raise ValueError("Unknown disposable bootstrap")
    (home / "bootstrap.php").write_text(
        bootstrap.replace(
            marker,
            "if ($role==='livecross') require __DIR__.'/livecross.php';\n" + marker,
        )
    )
    (home / "patch.php").write_bytes((existing / "patch.php").read_bytes())
    shelf = (HERE / "catch_renew_shelfstart_woo.php").read_text()
    helper = shelf[
        shelf.index("function shelf_need(") : shelf.index("function shelf_setup(")
    ]
    cart = shelf[
        shelf.index("function shelf_cart(") : shelf.index("if ($input['op']==='close')")
    ]
    old = (
        "return compact('status','started','finished','unit','shipping','fee','total');"
    )
    if cart.count(old) != 1:
        raise ValueError("Unknown guest cart")
    cart = cart.replace(
        old,
        "return compact('status','started','finished','unit','shipping','fee','total')+array_intersect_key($item,array_flip(['id','sku','variation']));",
    )
    (home / "livecross.php").write_text(
        (HERE / "catch_renew_livecross_store.php").read_text() + "\n" + helper + cart
    )


def run(reverse, probe):
    with runtime.store(bytecode=True) as ask, ThreadPoolExecutor(max_workers=4) as pool:

        def call(op, **args):
            start = clock()
            result = ask("livecross", op=op, **args)
            return {"start": start, "end": clock(), "data": result}

        version = ask("versions")
        setup = call("setup", reverse=reverse)
        rows = []
        pairs = list(product(ZONES, IDS))[:: -1 if reverse else 1]
        for i, (q, s, flag, _) in enumerate(CASES, 1):
            if probe and i not in (1, 12, 15, 18, 21, 33):
                continue
            publish = call("publish", units={"OW-Q": q, "OW-S": s}, flag=flag)
            read = call("read")
            jobs = {
                f"{zone}-{sku}": pool.submit(call, "cart", sku=sku, zone=zone)
                for zone, sku in pairs
            }
            carts = {k: v.result() for k, v in jobs.items()}
            rows.append(
                {"revision": i, "change": publish, "read": read, "carts": carts}
            )
            if probe or i % 7 == 0:
                print(
                    "reverse" if reverse else "first",
                    i,
                    flag,
                    flush=True,
                    file=sys.stderr,
                )
        return {"versions": version, "setup": setup, "rows": rows, "end": call("close")}


def main():
    if (
        sys.argv[1:] not in (["--probe"], ["--run"])
        or HERE != Path("/lab/optional")
        or Path("/home").exists()
        or Path("/run/user").exists()
        or socket.if_nameindex() != [(1, "lo")]
    ):
        raise ValueError("Requires private lab")
    probe = sys.argv[1:] == ["--probe"]
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        prepare(home)
        with patch.object(runtime, "HERE", home):
            records = [run(bool(i), probe) for i in range(1 if probe else 2)]
    print(json.dumps(records, separators=(",", ":")))


if __name__ == "__main__":
    main()
