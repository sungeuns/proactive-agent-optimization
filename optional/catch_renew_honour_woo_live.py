"""Disposable no-order WooCommerce guest cart price coverage trial."""

import json
import os
import socket
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from .woo import runtime

HERE = Path(__file__).resolve().parent
PHP = HERE / "catch_renew_honour_woo.php"


@contextmanager
def environment():
    if socket.if_nameindex() != [(1, "lo")] or HERE != Path("/lab/optional"):
        raise ValueError("Expected a private loopback namespace")
    os.umask(0o077)
    base = runtime.HERE
    src = (base / "bootstrap.php").read_text()
    tag = "if ($role==='store_return')"
    if src.count(tag) != 1:
        raise ValueError("Unexpected bootstrap")
    with tempfile.TemporaryDirectory() as tmp, patch.object(runtime, "HERE", Path(tmp)):
        (runtime.HERE / "bootstrap.php").write_text(
            src.replace(
                tag, "if ($role==='honour') require __DIR__.'/honour.php';\n" + tag
            )
        )
        (runtime.HERE / "patch.php").write_bytes((base / "patch.php").read_bytes())
        (runtime.HERE / "honour.php").write_bytes(PHP.read_bytes())
        with runtime.store(bytecode=True) as ask:
            yield ask


ARMS = ("base", "fixed", "adjust", "cap")
SCENES = {
    "same": (96000,),
    "one": (96001,),
    "some": (96350,),
    "full": (97000,),
    "lower": (95500,),
    "over": (97001,),
    "shipping": (97000, 4001),
    "fee": (97000, 4000, 1),
    "stock": (97000, 4000, 0, 0),
    "zone": (97000, 4000, 0, 2, "63122"),
    "sku": (97000, 4000, 0, 2, "04524", "OB"),
    "qty": (97000, 4000, 0, 2, "04524", "OA", 2),
}


def trial(rep, probe):
    with environment() as ask:

        def run(op, **args):
            return ask("honour", op=op, **args)

        d = {"versions": ask("versions"), "ids": run("setup"), "cases": []}

        def case(
            name, price, shipping=4000, fee=0, stock=2, zone="04524", sku="OA", qty=1
        ):
            state = run("set", price=price, shipping=shipping, fee=fee, stock=stock)

            def cart(arm):
                return run("cart", arm=arm, sku=sku, zone=zone, qty=qty)

            i = (len(d["cases"]) + rep * 2) % 4
            order = ARMS[i:] + ARMS[:i]
            if name in ("before", "at"):
                rows = [cart("base")]
            else:
                if name in ("edge", "late"):
                    t = d["terms"]["end"] + (50 if name == "edge" else 1100)
                    time.sleep(max(0, t / 1000 - time.time()))
                with ThreadPoolExecutor(max_workers=4) as pool:
                    rows = list(pool.map(cart, order))
            d["cases"].append({"name": name, "state": state, "rows": rows})
            print(
                rep,
                name,
                [
                    (r["arm"], r["bill"] and r["bill"]["total"], r["coupon"])
                    for r in rows
                ],
                file=sys.stderr,
                flush=True,
            )

        case("before", 97000)
        case("at", 96000)
        d["terms"] = run("issue", seconds=15)
        if probe:
            d["terms"] = run("issue", seconds=10)
        for name in tuple(SCENES)[:: -1 if rep else 1]:
            case(name, *SCENES[name])
        case("edge", 97000)
        case("late", 97000)
        d["end"] = run("close")
        return d


if __name__ == "__main__":
    probe = sys.argv[1:] == ["--probe"]
    if not probe and sys.argv[1:] != ["--run"]:
        raise ValueError("Pass --run or --probe")
    print(
        json.dumps(
            [trial(rep, probe) for rep in range(1 if probe else 2)],
            separators=(",", ":"),
        )
    )
