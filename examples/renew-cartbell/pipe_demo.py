"""Exercise the CartBell seller pipe and one private QuietBell account locally."""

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
    if (HERE / "cartbell.py").is_file():
        return HERE
    if HERE.name != "renew-cartbell" or HERE.parent.name != "examples":
        raise FileNotFoundError("Unpack cartbell.py alongside pipe_demo.py")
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
    (temp / "cartbell.py").write_bytes(
        (checkout / "tools/offerwatch_renew_cartbell.py").read_bytes()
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
        [sys.executable, "-I", "-B", "-S", str(root / "cartbell.py")],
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

        def quote(total):
            nonlocal revision, at
            while time.time_ns() // 1000000 <= at:
                time.sleep(0.001)
            at = time.time_ns() // 1000000
            revision += 1
            if total is None:
                publish([revision, at, "withdraw", []])
            else:
                publish([revision, at, "check", [total, 98000]])

        expect("ready")
        publish(["seller", "north", "fixed", ["OW-A", "OW-B"], until])
        quote(101000)
        quote(100000)
        expect("review", 2, "returned", [2, 2, 100000], 3)
        emit(revision=2, action="display", total=100000, mcpReads=3)
        quote(None)
        expect("withdraw", 3, 2)
        emit(revision=3, action="withdraw", entry=2)
        # A pause before a discount erases the previous high as crossing evidence.
        quote(101000)
        quote(None)
        quote(99000)
        expect("no-crossing", 6)
        emit(revision=6, action="no-crossing", reason="withdrawn-baseline")
        quote(101000)
        quote(99000)
        expect("review", 8, "skipped", None, 3)
        seller.stdin.close()
        expect("stop", 2)
        check(seller.wait(timeout=5) == reader.wait(timeout=8) == 0)
        check(reader.stdout.read() == b"")
        emit(revision=8, action="skipped", reason="revoked", mcpReads=3)
        emit(frames=revision, reviews=2, displays=1, visible=0, external=0)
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
    with tempfile.TemporaryDirectory(prefix="cartbell-") as folder:
        temp = Path(folder)
        trial(runtime(temp), temp)
