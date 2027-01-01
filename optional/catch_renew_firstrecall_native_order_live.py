"""All permutations of four synthetic buyers' reservation attempts."""

import itertools
import json
import socket
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstrecall_native_live as initial

runtime, need, ROOT = initial.runtime, initial.need, initial.ROOT
HERE = initial.HERE
HOOK = HERE / "catch_renew_firstrecall_native_order.php"
RUNNER = HERE / "catch_renew_firstrecall_native_order_run.sh"
PLAN = ROOT / "research/catch-renew-firstrecall-native-order-plan.ko.md"


def sources():
    files = [Path(__file__), HOOK, PLAN, RUNNER]
    return initial.sources() | {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in files
    }


def plans(zone):
    names = ["a3", "b2", "both"]
    orders = list(itertools.permutations(range(4)))
    if zone != "UTC":
        names.reverse()
        orders.reverse()
    return names, orders


def store(zone):
    need(Path.cwd() == Path("/lab") and socket.if_nameindex() == [(1, "lo")])
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        initial.prepare(folder)
        p = folder / "firstrecall.php"
        code = p.read_text()
        marker = "if ($op==='fr_create')"
        need(code.count(marker) == 1)
        p.write_text(code.replace(marker, "require __DIR__.'/order.php';\n" + marker))
        (folder / "order.php").write_bytes(HOOK.read_bytes())
        with (
            patch.object(runtime, "HERE", folder),
            runtime.store(zone, bytecode=True) as ask,
            ThreadPoolExecutor(max_workers=4) as pool,
        ):
            data = {
                "version": ask("versions"),
                "seed": ask("firstinbox", op="seed", prices=[60000, 50000]),
                "engines": ask("firstinbox", op="fg_create"),
                "setup": ask("firstinbox", op="fr_create"),
                "waves": [],
            }
            names, orders = plans(zone)
            for cid, name in enumerate(names, 1):
                row = wave(cid, name, orders, ask, pool)
                data["waves"].append(row)
                print(
                    zone,
                    name,
                    len(row["runs"]),
                    row["runs"][-1]["checked"],
                    file=sys.stderr,
                    flush=True,
                )
            data["orders"] = ask("firstinbox", op="end")
            return data


def wave(cid, name, orders, ask, pool):
    def run(op, **kwargs):
        return ask("firstinbox", op=op, cid=cid, **kwargs)

    first = cid * 10
    row = {
        "cid": cid,
        "case": name,
        "mode": "pause",
        "init": run("fg_init", limits=initial.base.HIGH),
    }
    row["prime"] = list(
        pool.map(lambda i: run("basket", key=first + i, slots=[0, 1]), range(4))
    )
    row["requests"] = [
        run(
            "fg_request", worker=None, free=False, locked=True, ttl=10000, key=first + i
        )
        for i in range(4)
    ]
    row["raised"] = run("rates", threshold=110001, fee=5000)
    row["shown"] = list(pool.map(lambda i: run("covered", key=first + i), range(4)))
    row["open"] = run("fr_open", lines=[[1, 1]] * 4 + initial.CASES[name])
    row["blocker"] = run("fr_hold", k=4)
    row["first"] = {
        "refresh": run("fr_refresh", mode="pause"),
        "views": list(pool.map(lambda i: run("covered", key=first + i), range(4))),
    }
    row["runs"] = run("fr_permute", permutations=orders)
    row["close"] = run("fr_clear", close=True)
    return row


if __name__ == "__main__":
    data = {
        "sources": sources(),
        "stores": [store(zone) for zone in initial.base.ZONES],
    }
    need(data["sources"] == sources())
    print(json.dumps(data, separators=(",", ":")))
