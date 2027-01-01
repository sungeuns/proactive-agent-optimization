"""Follow a typed seller stream with separate local price and restock permission."""

import json
import os
import select
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def runtime(temp):
    """Use the unpacked kit directly or stage the same files from the checkout."""
    if (HERE / "gate.py").is_file():
        return HERE
    if HERE.name != "renew-stockbell" or HERE.parent.name != "examples":
        raise FileNotFoundError("Unpack gate.py alongside pipe_demo.py")
    checkout = HERE.parents[1]
    sys.path.insert(0, str(checkout))
    try:
        from optional.catch_renew_quietbell_kit import components
    finally:
        sys.path.pop(0)
    for name, data in components().items():
        if name.endswith((".py", ".cjs")) and name not in (
            "deadline.cjs",
            "compare.py",
            "pipe_demo.py",
            "watch.cjs",
        ):
            (temp / name).write_bytes(data)
    (temp / "gate.py").rename(temp / "prior.py")
    for name, tool in [("gate.py", "stockbell.py"), ("stock.cjs", "stockbell.cjs")]:
        (temp / name).write_bytes(
            (checkout / "tools" / ("offerwatch_renew_" + tool)).read_bytes()
        )
    (temp / "watch.cjs").write_bytes((HERE / "watch.cjs").read_bytes())
    return temp


def check(ok):
    if not ok:
        raise RuntimeError("Unexpected public stream or private review result")


def emit(**fields):
    print(json.dumps(fields, separators=(",", ":")), flush=True)


def trial(root, temp):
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
            ["node", str(root / "watch.cjs"), str(until)],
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

        revision = at = 0

        def quote(total, state="ready"):
            nonlocal revision, at
            while time.time_ns() // 1000000 <= at:
                time.sleep(0.001)
            at = time.time_ns() // 1000000
            revision += 1
            publish([revision, at, total, state])

        expect("ready")
        market = {
            "shop": "seller",
            "zone": "north",
            "block": "fixed",
            "codes": ["OW-A"],
            "until": until,
        }
        publish([market, "json"])
        quote(100000)
        quote(None, "held")
        quote(100000)
        expect("review", 3, "returned", [3, 3, 100000, "return"], 3)
        emit(revision=3, action="display", reason="return", total=100000, mcpReads=3)
        quote(None, "unknown")
        expect("withdraw", 4, 3)
        emit(revision=4, action="withdraw", entry=3)
        quote(100000)
        expect("no-crossing", 5)
        emit(revision=5, action="no-crossing", reason="unknown")
        quote(None, "held")
        quote(100000)
        expect("review", 7, "skipped", None, 3)
        emit(revision=7, action="skipped", reason="returns-revoked", mcpReads=3)
        quote(101000)
        quote(99000)
        expect("review", 9, "returned", [9, 9, 99000, "price"], 3)
        emit(revision=9, action="display", reason="price", total=99000, mcpReads=3)
        quote(None, "held")
        expect("withdraw", 10, 9)
        seller.stdin.close()
        expect("stop", 3)
        check(seller.wait(timeout=5) == reader.wait(timeout=8) == 0)
        check(reader.stdout.read() == b"")
        emit(revision=10, action="withdraw", entry=9)
        emit(frames=revision, reviews=3, displays=2, visible=0, external=0)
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
    with tempfile.TemporaryDirectory(prefix="stockbell-") as folder:
        temp = Path(folder)
        trial(runtime(temp), temp)
