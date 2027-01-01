"""Sequential, order-balanced test of fresh PHP vs a warm private cache reset."""

import json
import os
import socket
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

from . import catch_renew_quietbell_store_warm as warm

cap = warm.cap
clock = warm.clock
OUT = cap.ROOT / "results/measured/catch-renew-quietbell-store-pair.json"


def sources():
    paths = [
        "optional/catch_renew_quietbell_store_pair.py",
        "research/catch-renew-quietbell-store-pair-plan.ko.md",
    ]
    return {
        **warm.sources(),
        **{k: sha256((cap.ROOT / k).read_bytes()).hexdigest() for k in paths},
    }


def run(home, reverse):
    with (
        warm.live.shop.runtime.store(bytecode=True) as ask,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):

        def call(op, **args):
            start = clock()
            result = ask("livecross", op=op, **args)
            return {"start": start, "end": clock(), "data": result}

        version = ask("versions")
        setup = call("setup", reverse=reverse)
        init = call("publish", units={"OW-Q": 96000, "OW-S": 95999}, flag="plain")
        call("qb_setup")
        path = home / ("reverse" if reverse else "first")
        path.mkdir()
        begin = clock()
        worker = pool.submit(call, "qb_loop", mode="flush", dir=str(path))
        warm.wait_for(path / "ready", worker)
        boot = [begin, clock()]
        rows = []
        for i in range(warm.N):
            row = {
                "write": call("qb_change", change=warm.WRITES[i], loss="none")
                if i in warm.WRITES
                else None
            }
            for branch in (
                ("fresh", "flush") if bool(i % 2) == reverse else ("flush", "fresh")
            ):
                if branch == "fresh":
                    row[branch] = call("qb_quote", timer=False)
                else:
                    start = clock()
                    (path / f"read{i}").touch()
                    result = path / f"result{i}"
                    warm.wait_for(result, worker)
                    receipt = json.loads(result.read_bytes())
                    row[branch] = {"start": start, "end": clock(), "data": receipt}
            rows.append(row)
        return {
            "version": version,
            "setup": setup,
            "init": init,
            "boot": boot,
            "rows": rows,
            "finished": worker.result(),
            "end": call("close"),
        }


def measure():
    before = sources()
    script = (cap.ROOT / cap.SCRIPT).read_text()
    old = "optional.catch_renew_crossing_woo_live"
    if script.count(old) != 1:
        raise ValueError("Unknown isolated wrapper")
    args = [
        "/bin/sh",
        "-c",
        script.replace(old, "optional.catch_renew_quietbell_store_pair"),
        cap.SCRIPT,
        "--lab",
    ]
    records = json.loads(
        subprocess.check_output(
            args,
            cwd=cap.ROOT,
            env={"PATH": "/usr/bin:/bin"},
            stdin=subprocess.DEVNULL,
            timeout=185,
        )
    )
    if before != sources():
        raise ValueError("source drift")
    return {"sources": before, "sessions": records}


if __name__ == "__main__":
    if sys.argv[1:] == ["--capture"] and not OUT.exists():
        raw = (json.dumps(measure(), separators=(",", ":")) + "\n").encode()
        with OUT.open("xb") as dest:
            dest.write(raw)
        print(sha256(raw).hexdigest())
    elif (
        sys.argv[1:] == ["--lab"]
        and warm.live.shop.HERE == Path("/lab/optional")
        and not Path("/home").exists()
        and not Path("/run/user").exists()
        and socket.if_nameindex() == [(1, "lo")]
    ):
        os.umask(0o077)
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            warm.live.prepare(home)
            with (home / "quiet.php").open("a") as dest:
                dest.write(
                    Path(warm.__file__)
                    .with_suffix(".php")
                    .read_text()
                    .removeprefix("<?php")
                )
            with warm.patch.object(warm.live.shop.runtime, "HERE", home):
                print(json.dumps([run(home, False), run(home, True)]))
    else:
        raise ValueError("fresh isolated collection only")
