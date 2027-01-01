"""Replay a policy change over local pipes. No store or cart access."""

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
SKU = "OW-Q-S"  # Local name for this exact request, two of Q and one of S.
OPTIONS = ["OW-Q", "OW-S"]
CAP = 292000
SHIPPING = 4000  # Fixed delivery scenario, separate from the seller's unit price.


def runtime(temp):
    """Use an unpacked kit directly or stage its engine from the checkout."""
    if (HERE / "gate.py").is_file():
        return HERE
    if HERE.name != "renew-lotbell" or HERE.parent.name != "examples":
        raise FileNotFoundError("Unpack gate.py alongside pipe_demo.py")
    sys.path.insert(0, str(HERE.parents[1]))
    try:
        from optional.catch_renew_lotbell_kit import engine

        files = engine()
    finally:
        sys.path.pop(0)
    for name, data in files.items():
        if name.endswith((".py", ".cjs")) or name == "history.jsonl":
            (temp / name).write_bytes(data)
    return temp


def check(ok):
    if not ok:
        raise RuntimeError("Unexpected seller signal or local review result")


def signals(root):
    """The second and third rows are the low-price pair. A fourth stops it."""
    choices = runpy.run_path(str(root / "lot.py"))
    rows = [
        choices["base"].parse(line)
        for line in (root / "history.jsonl").read_bytes().splitlines()
    ]
    check(len(rows) == 5)
    prior = -1
    frames = []
    for i, row in enumerate(rows, 1):
        check(
            set(row) == {"seq", "ms", "seller"}
            and type(row["seq"]) is int
            and row["seq"] == i
        )
        check(type(row["ms"]) is int and prior < row["ms"] < prior + 3000)
        prior = row["ms"]
        menu = row["seller"]
        answer = choices["choose"](menu, OPTIONS, 2, 1, SHIPPING, CAP)
        check(answer["verdict"] == ("over", "short", "possible", "over", "over")[i - 1])
        unit = 96000 if i in (2, 3) else 97000
        check(menu["units"] == [unit, unit])
        check(menu["allowed"] == (["11", "22"] if i == 2 else ["11", "12", "21", "22"]))
        frames.append((unit, menu["allowed"], 3 if answer["enough"] else 0))
    return frames[1:4]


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
        for rev, (unit, allowed, qty) in enumerate(quotes, 1):
            while time.time_ns() // 1000000 <= at:
                time.sleep(0.001)
            at = time.time_ns() // 1000000
            publish(
                [rev, at, "count", unit, SHIPPING, qty]
                if qty
                else [rev, at, "limit", None, None, 0]
            )
            row = {"revision": rev, "unit": unit, "allowed": allowed}
            if rev == 1:
                expect("observed", rev, rev, None)
                emit(**row, action="hold", reason="short")
            elif rev == 2:
                expect("review", 2, "returned", [2, 2, CAP, "return", 3], 3)
                emit(
                    **row,
                    action="display",
                    reason="return",
                    qty=3,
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
    with tempfile.TemporaryDirectory(prefix="lotbell-") as folder:
        temp = Path(folder)
        trial(runtime(temp), temp)
