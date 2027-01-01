"""Run the stand-alone host adapter with sample prices and disposable ledgers."""

import json
import os
import select
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PY = [sys.executable, "-I", "-B", "-S"]
APP = HERE / "OfferWatch-Roster.pyz"


def step(*args):
    return json.loads(subprocess.check_output([*PY, APP, *args], timeout=5))


def next_request(signal, previous, drop):
    """The prior request's one retry can already be in the pipe when we acknowledge."""
    token = signal()
    if previous is not None and token == previous:
        token = signal()
    expected = 1 if previous is None else int(previous) + 1
    if int(token) != expected:
        raise ValueError("Unexpected wake sequence")
    if drop and signal() != token:
        raise ValueError("Expected one retry")
    return token


def check(home):
    db, file, caps = [home / x for x in ("watch.db", "offers.csv", "private.csv")]
    caps.write_text("sku,budget_krw\nMug,100000\nCup,100000\nBag,100000\n")
    caps.chmod(0o600)
    t = time.time_ns() // 1000000

    def row(sku, rev, extra=0, available=1):
        return f"Demo,{sku},04524,{rev},{t - 4000 + rev * 1000},96000,{4000 + extra},{available},{t + 24000}\n"

    def publish(text):
        tmp = home / "new"
        tmp.write_text(text, encoding="ascii")
        os.replace(tmp, file)

    first = (
        "shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms\n"
    )
    first += "".join(row(k, 1) for k in ("Mug", "Cup", "Bag"))
    publish(first)
    step("enroll", db, file, caps, "--consent")
    out = []
    with subprocess.Popen(
        [*PY, HERE / "relay.py", db, file],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        bufsize=0,
    ) as watcher:

        def signal():
            if not select.select([watcher.stdout], [], [], 3)[0]:
                raise TimeoutError("No wake request")
            line = watcher.stdout.readline(32)
            if not line.endswith(b"\n") or not line.strip().isdigit():
                raise ValueError("Bad wake request")
            return line

        previous = None

        def accept(stage, expected, drop=False):
            nonlocal previous
            token = next_request(signal, previous, drop)
            result = step("inspect", db, file)
            names = [x["sku"] for x in result["items"]]
            if names != expected:
                raise ValueError("Unexpected check list")
            watcher.stdin.write(token)
            previous = token
            out.append({"stage": stage, "check": names})

        try:
            accept("start", [])
            # The expensive item was actually on sale to the public only for Mug.
            later = row("Mug", 3) + row("Cup", 3) + row("Bag", 3, 1)
            publish(first + row("Cup", 2, 1, 0) + row("Bag", 2, 1) + later)
            time.sleep(0.25)
            accept_late = (
                first
                + row("Mug", 2, 1)
                + row("Cup", 2, 1, 0)
                + row("Bag", 2, 1)
                + later
            )
            publish(accept_late)
            accept("history, missed signal and retry", ["Mug"], True)
            step("revoke", db, "Mug")
            accept("revoked", [])
        finally:
            watcher.stdin.close()
            if watcher.wait(timeout=4):
                raise ValueError("Watcher stopped")
    return {"simulation": True, "steps": out, "orders": 0, "alerts": 0}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        print(json.dumps(check(Path(folder).resolve()), ensure_ascii=False))
