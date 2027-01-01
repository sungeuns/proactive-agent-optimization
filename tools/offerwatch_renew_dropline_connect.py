"""Offline demo of two persistent processes with one interrupted price channel."""

import json
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path


def need(test):
    if not test:
        raise RuntimeError("Unexpected response from DropLine")


def now():
    return time.time_ns() // 1_000_000


def encode(obj):
    return json.dumps(obj, separators=(",", ":")).encode("ascii") + b"\n"


def command(directory, op):
    tool = (
        Path(__file__)
        .resolve()
        .with_name(
            "DropLine.py"
            if Path(__file__).name == "Connect.py"
            else "offerwatch_renew_dropline.py"
        )
    )
    args = [sys.executable, "-I", "-B", "-S", str(tool), op]
    if op in ("seller", "publish", "current"):
        return [*args, str(directory / "store.db"), "--approve-public-history"]
    return [*args, str(directory / "private.db")]


def once(directory, op, data=None, reject=False):
    r = subprocess.run(
        command(directory, op),
        input=encode(data) if data else b"",
        capture_output=True,
        check=False,
        timeout=10,
    )
    if reject:
        need((r.returncode, r.stdout, r.stderr.strip()) == (2, b"", b"hold"))
        return {"status": "hold"}
    need(r.returncode == 0 and not r.stderr)
    return json.loads(r.stdout)


@contextmanager
def stream(directory, op):
    with subprocess.Popen(
        command(directory, op), stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as child:

        def send(row):
            child.stdin.write(encode(row))
            child.stdin.flush()
            return json.loads(child.stdout.readline(8193))

        try:
            yield send
        finally:
            child.stdin.close()
            try:
                need(child.wait(timeout=5) == 0)
            except subprocess.TimeoutExpired:
                child.kill()
                raise


def exercise(directory):
    start = now() - 10000

    def edit(rev, amount):
        return {
            "shop": "Lab",
            "sku": "OW-D",
            "at": start + rev * 500,
            "rev": rev,
            "amount": amount,
        }

    def invoice(rev, price, *, old=False):
        # The shop's test oracle is separate from the agent's subscriber state.
        at = now() - (2000 if old else 0)
        return edit(rev, price) | {"at": at, "until": at + 1000}

    history = []

    def show(name, status, result):
        need(result["status"] == status)
        history.append({"event": name, **result})

    frame = once(directory, "seller", edit(0, 120000))
    show(
        "subscribe",
        "watching",
        once(directory, "enroll", {"cap": 110000, "frame": frame}),
    )
    with stream(directory, "publish") as publish:
        with stream(directory, "listen") as receive:
            # Disconnect after an increase. No low price is read by this process.
            show("connected", "high", receive(publish(edit(1, 122000))))
        publish(edit(2, 108000))
        publish(edit(3, 101000))
        with stream(directory, "listen") as receive:
            saved = once(directory, "current")
            show("reconnect", "check", receive(saved))
            show(
                "expired_quote",
                "hold",
                once(directory, "quote", invoice(3, 101000, old=True), reject=True),
            )
            reserved = once(directory, "quote", invoice(3, 101000))
            need(reserved["entry"] == 2)
            show("fresh_quote", "reserved", reserved)
            show("duplicate", "quiet", receive(saved))
            show("back_up", "high", receive(publish(edit(4, 120000))))
            show("same_price_new_drop", "check", receive(publish(edit(5, 101000))))
            show("unsubscribe", "retired", once(directory, "retire"))
            show("in_flight", "retired", once(directory, "quote", invoice(5, 101000)))
            show("after_stop", "retired", receive(publish(edit(6, 99000))))
    return history


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        for record in exercise(Path(folder).resolve()):
            sys.stdout.buffer.write(encode(record))
