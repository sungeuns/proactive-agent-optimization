"""Measure fee update hooks and private FIFO arrivals inside the pinned disposable Woo lab."""

import argparse
import json
import os
import tempfile
import time
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from optional import lead_woo as store
from tools.sale_times import require

OUTPUT = store.REPORT.with_name("notice-woo.json")
ROLE = """if ($role==='notice' || ($role==='lead_woo' && $input['op']==='cart')) {
    require __DIR__.'/notice.php';
}
"""
STEPS = (
    ("pack", 0),
    ("blocked", 2200),
    ("rollback", 2200),
    ("roundtrip", 2200),
    ("silent", 2200),
    ("silent", 0),
    ("file", 1),
    ("file", 0),
    ("flat", 2500),
    ("title", 0),
    ("price", 97500),
    ("other", 92000),
    ("description", 0),
    ("bad", 0),
    ("denied", 99000),
    ("meta", 99000),
    ("meta", 97500),
    ("minimum", 97000),
    ("flat", 4000),
    ("minimum", 95000),
    ("flat", 2500),
    ("minimum", 100000),
    ("price", 102000),
    ("price", 97500),
)
CYCLE = (
    ("pack", 2200),
    ("pack", 0),
    ("flat", 4000),
    ("flat", 2500),
    ("price", 99000),
    ("price", 97500),
)


GATE_OUTPUT = OUTPUT.with_name("notice-woo-gate.json")
DELAYS = (1, 10, 50, 250, -1, -2)


def measure(*, gate=False):
    with (
        tempfile.TemporaryDirectory(prefix="ow-notice-", dir="/tmp") as home,
        patch.object(store, "ROLE", ROLE + store.ROLE),
        store.shop() as (ask, _, _),
    ):
        versions = ask("versions")
        require(ask("notice", op="prepare") == {"prepared": True})

        def quote():
            row = ask("lead_woo", op="cart", id=11)
            require(
                row["id"] == 11
                and row["sku"] == "LEAD-B"
                and row["currency"] == "KRW"
                and row["tax"] == 0
                and row["status"] == "added"
            )
            return [row[k] for k in ("unit", "shipping", "fee", "total")]

        initial = quote()
        pipe = Path(home) / "events"
        os.mkfifo(pipe, mode=0o600)
        fd = os.open(pipe, os.O_RDWR)
        arrivals = []
        schedule = list(STEPS + CYCLE * 6)
        delays = []
        if gate:
            schedule = list(CYCLE * len(DELAYS))
            delays = [delay for delay in DELAYS for _ in CYCLE]
            os.mkfifo(pipe.with_name("ack"), mode=0o600)
            ackfd = os.open(pipe.with_name("ack"), os.O_RDWR)

        def observe():
            pending = b""
            while True:
                packet = os.read(fd, 4096)
                at = time.monotonic_ns()
                pending += packet
                while b"\n" in pending:
                    frame, pending = pending.split(b"\n", 1)
                    if frame == b"stop":
                        return
                    seq, idx = map(int, frame.split())
                    arrivals.append((seq, idx, at))
                    if gate and idx == 1 and delays[seq] != -1:
                        if delays[seq] > 0:
                            time.sleep(delays[seq] / 1000)
                        os.write(
                            ackfd, (frame if delays[seq] > 0 else b"other") + b"\n"
                        )

        reader = Thread(target=observe, daemon=True)
        reader.start()
        rows = []
        try:
            for seq, (name, value) in enumerate(schedule):
                start = time.monotonic_ns()
                data = ask(
                    "notice", seq=seq, pipe=str(pipe), ack=gate, op=name, value=value
                )
                returned = time.monotonic_ns()
                cart = quote()
                rows.append(
                    {
                        "op": name,
                        "value": value,
                        "start": start,
                        **data,
                        "returned": returned,
                        "cart": cart,
                    }
                )
                print(
                    seq,
                    name,
                    value,
                    data["status"],
                    cart,
                    [e[0] for e in data["events"]],
                    flush=True,
                )
        finally:
            os.write(fd, b"stop\n")
            reader.join(3)
            os.close(fd)
            if gate:
                os.close(ackfd)
        require(not reader.is_alive())
        expected = [
            (seq, idx)
            for seq, row in enumerate(rows)
            for idx, e in enumerate(row["events"])
            if e[2] is not None
        ]
        require(expected == [(seq, idx) for seq, idx, _ in arrivals])
        for row in rows:
            for event in row["events"]:
                event.append(None)
        for seq, idx, at in arrivals:
            rows[seq]["events"][idx][3] = at
        orders = ask("orders")["count"]
    base = {"versions": versions, "initial": initial, "rows": rows, "orders": orders}
    if gate:
        base["delays"] = delays
    return base


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--measure", action="store_true", required=True)
    cli.add_argument("--gate", action="store_true")
    gate = cli.parse_args().gate
    result = measure(gate=gate)
    (GATE_OUTPUT if gate else OUTPUT).write_text(
        json.dumps(result, separators=(",", ":")) + "\n"
    )
