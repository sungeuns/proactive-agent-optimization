"""One public inventory stream, one private two-unit request, no external display."""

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
    if HERE.name != "renew-unitbell" or HERE.parent.name != "examples":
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
    for name, tool in [("gate.py", "unitbell.py"), ("unit.cjs", "unitbell.cjs")]:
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

        def quote(kind, left=None, unit=None):
            nonlocal revision, at
            if kind != "limit":
                while time.time_ns() // 1000000 <= at:
                    time.sleep(0.001)
                at = time.time_ns() // 1000000
            revision += 1
            shipping = 4000 if unit is not None else None
            publish([revision, at, kind, unit, shipping, left])

        expect("ready")
        market = {
            "shop": "seller",
            "zone": "north",
            "block": "fixed",
            "codes": ["OW-A"],
            "until": until,
        }
        publish([market, "json"])
        quote("count", 3, 97000)
        quote("count", 3, 96000)
        expect("review", 2, "returned", [2, 2, 196000, "price", 2], 3)
        emit(
            revision=2,
            action="display",
            reason="price",
            qty=2,
            total=196000,
            mcpReads=3,
        )
        # A ceiling below two can stop the display. A higher one cannot start it.
        quote("limit", 2)
        expect("observed", 3, 2, 2)
        emit(revision=3, action="keep", limit=2, entry=2, basis=2)
        quote("count", 2, 96000)
        expect("observed", 4, 4, 2)
        emit(revision=4, action="keep", count=2, entry=2, basis=4)
        quote("limit", 1)
        expect("withdraw", 5, 2)
        emit(revision=5, action="withdraw", limit=1, entry=2)
        quote("limit", 3)
        expect("observed", 6, 5, None)
        emit(revision=6, action="no-crossing", reason="limit-only", limit=3)
        quote("pair", 2, 96000)
        expect("review", 7, "returned", [7, 7, 196000, "return", 2], 3)
        emit(
            revision=7,
            action="display",
            reason="return",
            qty=2,
            total=196000,
            mcpReads=3,
        )
        quote("unknown")
        expect("withdraw", 8, 7)
        emit(revision=8, action="withdraw", reason="unknown", entry=7)
        quote("pair", 2, 96000)
        expect("observed", 9, 9, None)
        emit(revision=9, action="no-crossing", reason="unknown")
        quote("count", 1, 96000)
        quote("count", 3, 96000)
        expect("review", 11, "skipped", None, 3)
        seller.stdin.close()
        expect("stop", 3)
        check(seller.wait(timeout=5) == reader.wait(timeout=8) == 0)
        check(reader.stdout.read() == b"")
        emit(revision=11, action="skipped", reason="quantity-changed", mcpReads=3)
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
    with tempfile.TemporaryDirectory(prefix="unitbell-") as folder:
        temp = Path(folder)
        trial(runtime(temp), temp)
