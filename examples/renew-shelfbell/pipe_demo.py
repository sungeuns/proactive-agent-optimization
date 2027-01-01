"""Replay only the seller signals through a local follower and MCP resource."""

import json
import os
import runpy
import select
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKU = "OW-Q"
SHIPPING = 4000  # Fixed delivery scenario, separate from the seller's unit price.


def runtime(temp):
    """Use an unpacked kit directly or stage its engine from the checkout."""
    if (HERE / "gate.py").is_file():
        return HERE
    if HERE.name != "renew-shelfbell" or HERE.parent.name != "examples":
        raise FileNotFoundError("Unpack gate.py alongside pipe_demo.py")
    sys.path.insert(0, str(HERE.parents[1]))
    try:
        from optional.catch_renew_shelfbell_kit import engine

        files = engine()
    finally:
        sys.path.pop(0)
    for name, data in files.items():
        if name.endswith((".py", ".cjs")) or name == "observations.json":
            (temp / name).write_bytes(data)
    return temp


def check(ok):
    if not ok:
        raise RuntimeError("Unexpected seller signal or local review result")


def signals(root):
    compare = runpy.run_path(str(root / "compare.py"))
    rows = compare["parse"]((root / "observations.json").read_text(encoding="utf-8"))
    check(type(rows) is list and len(rows) == 5)
    quotes = []
    for row in rows:
        item = compare["read"]("seller", row["seller"], SKU, 1)
        quotes.append((item["unit"], item["max"]))
    # This fixture is a self-test. Never substitute fallback values on failure.
    check(quotes == [(97000, 2), (96000, 0), (96000, 1), (96000, 2), (96000, 0)])
    return quotes


def emit(**fields):
    print(json.dumps(fields, separators=(",", ":")), flush=True)


def trial(root, temp):
    quotes = signals(root)
    until = time.time_ns() // 1000000 + 60000
    seller = subprocess.Popen(
        [sys.executable, "-I", "-B", "-S", str(root / "gate.py"), "--publish"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        env={},
        bufsize=0,
    )
    reader = None
    try:
        reader = subprocess.Popen(
            ["node", str(root / "watch.cjs"), str(until), sys.executable],
            stdin=seller.stdout,
            stdout=subprocess.PIPE,
            env={"PATH": os.environ["PATH"], "TMPDIR": str(temp)},
            bufsize=0,
        )
        seller.stdout.close()

        def expect(*fields):
            check(select.select([reader.stdout], [], [], 8)[0])
            check(json.loads(reader.stdout.readline()) == list(fields))

        def publish(row):
            line = (json.dumps(row) + "\n").encode("ascii")
            check(seller.stdin.write(line) == len(line))

        expect("ready")
        market = {
            "shop": "seller",
            "zone": "north",
            "block": "fixed",
            "codes": [SKU],
            "until": until,
        }
        publish([market, "json"])
        at = 0
        for rev, (unit, left) in enumerate(quotes, 1):
            while time.time_ns() // 1000000 <= at:
                time.sleep(0.001)
            at = time.time_ns() // 1000000
            publish([rev, at, "pair", unit, SHIPPING, left])
            row = {"revision": rev, "unit": unit, "pair": left}
            if rev < 4:
                expect("observed", rev, rev, None)
                emit(**row, action="hold", reason="price" if rev == 1 else "short")
            elif rev == 4:
                expect("review", 4, "returned", [4, 4, 196000, "return", 2], 3)
                emit(
                    **row,
                    action="display",
                    reason="return",
                    qty=2,
                    total=196000,
                    mcpReads=3,
                )
            else:
                expect("withdraw", 5, 4)
                emit(**row, action="withdraw", entry=4)
        seller.stdin.close()
        expect("stop", 1)
        check(seller.wait(timeout=5) == reader.wait(timeout=8) == 0)
        check(reader.stdout.read() == b"")
        emit(
            frames=5,
            reviews=1,
            displays=1,
            withdrawals=1,
            mcpReads=3,
            visible=0,
            external=0,
        )
    finally:
        for child in (seller, reader):
            if child is None:
                continue
            if child.poll() is None:
                child.kill()
                child.wait()
            if child.stdin:
                child.stdin.close()
            child.stdout.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="shelfbell-") as folder:
        temp = Path(folder)
        trial(runtime(temp), temp)
