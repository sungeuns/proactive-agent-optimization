"""Optional follow-up in a fresh isolated shop. Local worker visibility and cost."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_quietbell_store_capture as cap
from . import catch_renew_quietbell_store_live as live

OUT = cap.ROOT / "results/measured/catch-renew-quietbell-store-warm.json"
N = 30
LANES = ("fields", "cached", "flush")
WRITES = {i: op for i, op in live.lab.OPS.items() if i <= 22}
WRITES.update({23: "silentRelease", 24: "queenLow"})
clock = time.monotonic_ns


def sources():
    paths = [
        "optional/catch_renew_quietbell_store_warm.php",
        "optional/catch_renew_quietbell_store_warm.py",
        "research/catch-renew-quietbell-store-warm-plan.ko.md",
    ]
    return {
        **cap.sources(),
        **{p: sha256((cap.ROOT / p).read_bytes()).hexdigest() for p in paths},
    }


def wait_for(path, job):
    start = clock()
    while not path.exists():
        if job.done() and not path.exists():
            job.result()
            raise ValueError("Missing reply")
        if clock() - start > 15_000_000_000:
            raise TimeoutError("isolated worker")
        time.sleep(0.0005)


def run(home):
    live.prepare(home)
    with (home / "quiet.php").open("a") as target:
        target.write(
            Path(__file__).with_suffix(".php").read_text().removeprefix("<?php")
        )
    with (
        patch.object(live.shop.runtime, "HERE", home),
        live.shop.runtime.store(bytecode=True) as ask,
        ThreadPoolExecutor(max_workers=7) as pool,
    ):

        def call(op, **args):
            start = clock()
            result = ask("livecross", op=op, **args)
            return {"start": start, "end": clock(), "data": result}

        version = ask("versions")
        setup = call("setup", reverse=False)
        init = call("publish", units={"OW-Q": 96000, "OW-S": 95999}, flag="plain")
        call("qb_setup")
        boot = {}
        tasks = {}
        for name in LANES:
            path = home / name
            path.mkdir()
            start = clock()
            tasks[name] = pool.submit(call, "qb_loop", mode=name, dir=str(path))
            wait_for(path / "ready", tasks[name])
            boot[name] = [start, clock()]
        rows = []
        for i in range(N):
            change = (
                call("qb_change", change=WRITES[i], loss="none")
                if i in WRITES
                else None
            )
            warm = {}
            for name in LANES:
                path = home / name
                start = clock()
                (path / f"read{i}").touch()
                result = path / f"result{i}"
                wait_for(result, tasks[name])
                data = json.loads(result.read_bytes())
                warm[name] = {"start": start, "end": clock(), "data": data}
            pending = {
                k: pool.submit(call, "cart", sku=k, zone="04524")
                for k in live.lab.CODES
            }
            fresh = pool.submit(call, "qb_quote", timer=False)
            probe = call("qb_probe")
            rows.append(
                {
                    "i": i,
                    "write": change,
                    "warm": warm,
                    "fresh": fresh.result(),
                    "probe": probe,
                    "cart": {k: v.result() for k, v in pending.items()},
                }
            )
        finished = {name: job.result() for name, job in tasks.items()}
        return {
            "version": version,
            "setup": setup,
            "init": init,
            "boot": boot,
            "rows": rows,
            "finished": finished,
            "end": call("close"),
        }


def measure():
    before = sources()
    script = (cap.ROOT / cap.SCRIPT).read_text()
    old = "optional.catch_renew_crossing_woo_live"
    if script.count(old) != 1:
        raise ValueError("Unknown isolated invocation")
    args = [
        "/bin/sh",
        "-c",
        script.replace(old, "optional.catch_renew_quietbell_store_warm"),
        cap.SCRIPT,
        "--lab",
    ]
    record = json.loads(
        subprocess.check_output(
            args,
            stdin=subprocess.DEVNULL,
            cwd=cap.ROOT,
            env={"PATH": "/usr/bin:/bin"},
            timeout=150,
        )
    )
    if before != sources():
        raise ValueError("capture source changed")
    return {"sources": before, "session": record}


def main():
    if sys.argv[1:] == ["--capture"] and not OUT.exists():
        raw = (json.dumps(measure(), separators=(",", ":")) + "\n").encode()
        with OUT.open("xb") as target:
            target.write(raw)
        print(sha256(raw).hexdigest())
        return
    if (
        sys.argv[1:] != ["--lab"]
        or live.shop.HERE != Path("/lab/optional")
        or Path("/home").exists()
        or Path("/run/user").exists()
        or socket.if_nameindex() != [(1, "lo")]
    ):
        raise ValueError("Requires private shop")
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(run(Path(tmp))))


if __name__ == "__main__":
    main()
