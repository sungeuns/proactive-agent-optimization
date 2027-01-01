"""Isolated local CLI workers. At most four workers, temporary drafts only."""

import json
import shutil
import socket
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from .woo import runtime

HERE = Path(__file__).resolve().parent
SCHEDULE = [
    ([1, 1], ["A"] * 4),
    ([3, 1], ["A"] * 4),
    ([3, 1], ["AA"] * 4),
    ([3, 1], ["AA", "A"] * 2),
    ([4, 1], ["AB", "BA"] * 2),
    ([1, 1], ["AB", "BA", "A", "B"]),
]


def prepare(dest):
    code = (runtime.HERE / "bootstrap.php").read_text()
    marker = "if ($role==='discovery') {"
    if code.count(marker) != 1:
        raise ValueError("Unexpected bootstrap")
    (dest / "bootstrap.php").write_text(
        code.replace(
            marker, "if ($role==='contend') require __DIR__.'/contend.php';\n" + marker
        )
    )
    shutil.copyfile(runtime.HERE / "patch.php", dest / "patch.php")
    shutil.copyfile(HERE / "catch_renew_contend.php", dest / "contend.php")


def wave(ask, pool, j):
    intervene = j >= 36
    stock, orders = ([1, 1], ["AB", "A", "B"]) if intervene else SCHEDULE[j % 6]
    directory = runtime.HERE

    def run(op, **kw):
        return ask("contend", op=op, j=j, **kw)

    def marker(name):
        return directory / f"g{j}-{name}"

    def await_file(name):
        until = time.monotonic() + 15
        while not marker(name).is_file():
            if time.monotonic() > until:
                raise TimeoutError("Temporary worker barrier timeout")
            for guest in workers:
                if guest.done() and guest.exception():
                    guest.result()
            time.sleep(0.002)

    def unlock(name):
        path = marker(name)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(str(time.time_ns() // 1000 + 25_000))
        tmp.replace(path)

    result = {
        "j": j,
        "stock": stock,
        "orders": orders,
        "init": run("init", stock=stock, orders=orders),
    }
    workers = [
        pool.submit(run, "guest", k=k, intervene=intervene)
        for k in range(2 if intervene else 4)
    ]
    for k in range(len(workers)):
        await_file(f"ready{k}")
    if intervene:
        result["block"] = run("reserve", k=2)
        result["blocked"] = run("state")
        unlock("go0")
        await_file("paused")
        result["during"] = run("state")
        unlock("go1")
        workers[1].result()
        result["waiting"] = run("state")
        unlock("resume")
    else:
        unlock("go")
    guests = [worker.result() for worker in workers]
    result["guests"] = guests
    result["settled"] = run("state")
    failures = [k for k, x in enumerate(guests) if x["attempt"]["result"] != "ok"]
    if failures:
        loser = 1 if intervene else failures[0]
        result["retry"] = run("reserve", k=loser)
        result["retried"] = run("state")
        if not intervene:
            result["released"] = run("release")
            result["again"] = run("reserve", k=loser)
            result["restored"] = run("state")
    result["closed"] = run("close")
    return result


def trial():
    rows = []
    with runtime.store(bytecode=True) as ask, ThreadPoolExecutor(max_workers=4) as pool:
        versions = ask("versions")
        for j in range(39):
            row = wave(ask, pool, j)
            rows.append(row)
            times = [g["attempt"]["start"] for g in row["guests"]]
            print(
                j,
                max(times) - min(times),
                row["settled"]["ledger"],
                file=sys.stderr,
                flush=True,
            )
    return {"versions": versions, "rows": rows}


if __name__ == "__main__":
    if Path.cwd() != Path("/lab") or [k for _, k in socket.if_nameindex()] != ["lo"]:
        raise SystemExit(1)
    with tempfile.TemporaryDirectory() as tmp:
        prepare(Path(tmp))
        with patch.object(runtime, "HERE", Path(tmp)):
            print(json.dumps(trial(), separators=(",", ":")))
