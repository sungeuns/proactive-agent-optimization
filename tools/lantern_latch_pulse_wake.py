"""Local pipe for one store and one watcher. Signals convey no price or authority."""

import argparse
import os
import select
import sqlite3
import sys
import time
from pathlib import Path

from . import lantern_latch_pulse as p
from . import lantern_latch_pulse_continuous as live

SIGNAL = b"!"


def fell(history, seq):
    """A strict drop retains the immediate predecessor on the maxima stack."""
    return any(len(rows) > 1 and rows[-2][1] == seq - 1 for _, rows in history.values())


def publish(source, series, raw):
    """Use a single serialized publisher. Signal only after the source commits."""
    result = live.capture(source, series, raw)
    if result["status"] != "changed":
        return b""
    state = live._snapshot(source, series, live.AGE_MS)
    seq = result["through"]
    p.need(state["head"][0] == seq and state["head"][1] == result["observed"])
    return SIGNAL if fell(state["history"], seq) else b""


def schedule(fd, checks, seconds):
    """A bounded listener. Wake-ups do not postpone the fallback timer."""
    p.need(type(checks) is int and 1 <= checks <= 86400)
    p.need(type(seconds) is int and 1 <= seconds <= 86400)
    deadline = time.monotonic() + seconds
    yield "startup"
    for _ in range(1, checks):
        while True:
            delay = deadline - time.monotonic()
            if delay <= 0:
                # Skip already elapsed ticks if the host was suspended.
                deadline += (1 + int(-delay // seconds)) * seconds
                yield "timer"
                break
            if fd is None:
                time.sleep(delay)
                continue
            ready, _, _ = select.select([fd], [], [], delay)
            if not ready:
                continue
            signals = os.read(fd, 4096)
            if not signals:
                fd = None
                continue
            p.need(signals == SIGNAL * len(signals))
            yield "signal"
            break


def listen(device, source, series, fd, *, checks, seconds, age_ms=live.AGE_MS):
    """Yield private recheck state. Duplicate hints cannot acknowledge any work."""
    for reason in schedule(fd, checks, seconds):
        result = live.follow(device, source, series, age_ms=age_ms)
        yield {"reason": reason, "result": result}
        if result["status"] == "withdrawn":
            break


def main():
    app = argparse.ArgumentParser(description=__doc__, prog=sys.argv[0] + " wake")
    commands = app.add_subparsers(dest="op", required=True)
    send = commands.add_parser(
        "publish",
        help="Capture one complete CSV/TSV on stdin. Emit ! only on a price drop.",
    )
    recv = commands.add_parser(
        "listen", help="Recheck at startup, on ! and on a timer. Results are private."
    )
    recv.add_argument("device", type=Path)
    for cmd in (send, recv):
        cmd.add_argument("source", type=Path)
        cmd.add_argument("series")
    recv.add_argument(
        "--checks",
        type=int,
        required=True,
        help="Bound the total number of checks, including startup",
    )
    recv.add_argument(
        "--seconds", type=int, default=60, help="Fallback interval in seconds"
    )
    recv.add_argument(
        "--age", type=int, default=90, help="Maximum source age in seconds"
    )
    args = app.parse_args(sys.argv[2:])
    try:
        if args.op == "publish":
            raw = sys.stdin.buffer.read(p.importer.LIMIT + 1)
            sys.stdout.buffer.write(publish(args.source, args.series, raw))
            sys.stdout.buffer.flush()
        else:
            for row in listen(
                args.device,
                args.source,
                args.series,
                sys.stdin.fileno(),
                checks=args.checks,
                seconds=args.seconds,
                age_ms=args.age * 1000,
            ):
                print(p.encode(row).decode("ascii"), flush=True)
    except (
        OSError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        AttributeError,
        OverflowError,
        RecursionError,
        sqlite3.Error,
    ):
        app.error(
            "Hold. Check the local pipe, fresh exports and matching watch databases. A publication may have committed."
        )
