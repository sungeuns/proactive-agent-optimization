"""Replay selected shared-stock observations locally. No store or cart access."""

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
SKU = "OW-Q-S"  # Local name for this exact request, one of each option.
OPTIONS = ["OW-Q", "OW-S"]
CAP = 196000
SHIPPING = 4000  # Fixed delivery scenario, separate from the seller's unit price.


def runtime(temp):
    """Use an unpacked kit directly or stage its engine from the checkout."""
    if (HERE / "gate.py").is_file():
        return HERE
    if HERE.name != "renew-twinbell" or HERE.parent.name != "examples":
        raise FileNotFoundError("Unpack gate.py alongside pipe_demo.py")
    sys.path.insert(0, str(HERE.parents[1]))
    try:
        from optional.catch_renew_twinbell_kit import engine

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
    """Rearrange two observed states for the lesson, independent of file order."""
    compare = runpy.run_path(str(root / "compare.py"))
    parse, evaluate = compare["parse"], compare["evaluate"]
    rows = json.loads(
        (root / "observations.json").read_bytes(), object_pairs_hook=compare["unique"]
    )
    check(type(rows) is list)
    shared = {}
    for row in rows:
        check(type(row) is dict and type(row.get("seller")) is str)
        data = parse(row["seller"].encode())
        result = evaluate(data, 1, 1, SHIPPING, CAP)
        check(result["skus"] == OPTIONS)
        if result["relation"] != "shared":
            continue
        first, second = data["items"]
        check(first["unit"] == second["unit"] == 96000)
        check(result["total"] == CAP and result["need"] == [2])
        left = first["left"]
        check(left == second["left"] and result["enough"] is (left >= 2))
        check(result["verdict"] == ("possible" if left >= 2 else "short"))
        # The receiver watches this combination only. One shared piece cannot
        # satisfy it, even when each option can be added separately.
        pair = 2 if result["verdict"] == "possible" else 0
        shared[left] = (first["unit"], left, pair)
    enough = [n for n in shared if n >= 2]
    check(1 in shared and enough)
    return [shared[1], shared[min(enough)], shared[1]]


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
        for rev, (unit, left, pair) in enumerate(quotes, 1):
            while time.time_ns() // 1000000 <= at:
                time.sleep(0.001)
            at = time.time_ns() // 1000000
            publish([rev, at, "pair", unit, SHIPPING, pair])
            row = {"revision": rev, "unit": unit, "left": left, "pair": pair}
            if rev == 1:
                expect("observed", rev, rev, None)
                emit(**row, action="hold", reason="short")
            elif rev == 2:
                expect("review", 2, "returned", [2, 2, CAP, "return", 2], 3)
                emit(
                    **row,
                    action="display",
                    reason="return",
                    qty=2,
                    total=CAP,
                    mcpReads=3,
                )
            else:
                expect("withdraw", 3, 2)
                emit(**row, action="withdraw", entry=2)
        seller.stdin.close()
        expect("stop", 1)
        check(seller.wait(timeout=5) == reader.wait(timeout=8) == 0)
        check(reader.stdout.read() == b"")
        emit(
            frames=3,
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
    with tempfile.TemporaryDirectory(prefix="twinbell-") as folder:
        temp = Path(folder)
        trial(runtime(temp), temp)
