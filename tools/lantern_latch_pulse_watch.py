"""Per-product watches on one trusted Linux host. Output is private. No sends."""

import argparse
import sqlite3
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from . import lantern_latch_pulse as p
from . import lantern_latch_pulse_cli as cli
from . import lantern_latch_pulse_continuous as live
from . import lantern_latch_pulse_local as old


def demo():
    """One synthetic run, using only temporary merchant and device databases."""
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp).resolve()
        src, dev, other, legacy, initial = (
            root / name for name in ("source", "device", "wide", "old", "initial")
        )
        caps = {"COFFEE": 100000, "BOOK": 100000}
        for n in range(1, 44):
            total = 102000 if n == 2 else 99000 if n % 2 else 98000
            price = 102000 if n <= 41 else 98000
            dt = datetime(2026, 12, 1, 10, n, tzinfo=UTC)
            when = dt.isoformat()
            period = "2026-12-01T10:00:00Z/2026-12-01T18:00:00Z"
            sheet = (
                "id,price,sale_price,sale_price_effective_date,shipping,availability,observed_at\n"
                f"COFFEE,120000 KRW,{total - 4000} KRW,{period},KR:::4000 KRW,in_stock,{when}\n"
                f"BOOK,120000 KRW,{price - 4000} KRW,{period},KR:::4000 KRW,in_stock,{when}\n"
            ).encode()
            now = int(dt.timestamp() * 1000) + 10
            with patch.object(p.f, "now", return_value=now):
                live.capture(src, "Cafe", sheet)
                old.capture(legacy, "Cafe", sheet)
                if n == 1:
                    live.enroll(dev, src, "Cafe", caps)
                    live.enroll(other, src, "Cafe", caps | {"COFFEE": 103000})
                    old.enroll(initial, legacy, "Cafe", caps)
        with patch.object(p.f, "now", return_value=now):
            try:
                old.follow(initial, legacy, "Cafe")
            except ValueError:
                pass
            else:
                raise ValueError("Expected a bounded history")
            first = live.follow(dev, src, "Cafe")
            wider = live.follow(other, src, "Cafe")
            return {
                "changes_after_enrollment": first["through"] - 1,
                "catalog_window_exceeded": True,
                "pending": first["pending"],
                "wider_budget_pending": wider["pending"],
                "unknown": first["unknown"],
                "sent": False,
                "may_display": False,
            }


def parser():
    app = argparse.ArgumentParser(prog=sys.argv[0] + " watch", description=__doc__)
    commands = app.add_subparsers(dest="op", required=True)
    commands.add_parser("demo", help="Replay 43 local observations. No setup required.")
    capture = commands.add_parser(
        "capture", help="Read one complete dated CSV or TSV on stdin"
    )
    capture.add_argument("source", type=Path)
    capture.add_argument("series")
    for op, desc in (
        ("start", "Enroll without alerting"),
        ("resume", "Read private recheck candidates"),
    ):
        cmd = commands.add_parser(op, help=desc)
        cmd.add_argument("device", type=Path)
        cmd.add_argument("source", type=Path)
        cmd.add_argument("series")
        cmd.add_argument(
            "--age", type=int, default=90, help="Maximum source age in seconds"
        )
        if op == "start":
            cmd.add_argument("budgets", type=Path)
        else:
            cmd.add_argument("--checks", type=int, default=1)
            cmd.add_argument("--seconds", type=int, default=5)
    commands.add_parser(
        "withdraw", help="Erase the device watch and stop future work"
    ).add_argument("device", type=Path)
    return app


def run(args):
    if args.op == "demo":
        return demo()
    if args.op == "capture":
        return live.capture(
            args.source, args.series, sys.stdin.buffer.read(p.importer.LIMIT + 1)
        )
    if args.op == "withdraw":
        return live.withdraw(args.device)
    if args.op == "start":
        return live.enroll(
            args.device,
            args.source,
            args.series,
            cli.budgets(args.budgets),
            age_ms=args.age * 1000,
        )
    p.need(
        args.op == "resume" and 1 <= args.checks <= 86400 and 1 <= args.seconds <= 3600
    )
    for i in range(args.checks):
        if i:
            time.sleep(args.seconds)
        report = live.follow(
            args.device, args.source, args.series, age_ms=args.age * 1000
        )
        if report["status"] == "withdrawn" or i + 1 == args.checks:
            return report
        print(p.encode(report).decode("ascii"), flush=True)


def main():
    app = parser()
    args = app.parse_args(sys.argv[2:])
    try:
        print(p.encode(run(args)).decode("ascii"))
    except (
        OSError,
        ValueError,
        sqlite3.Error,
        TypeError,
        OverflowError,
        KeyError,
        AttributeError,
        IndexError,
        RecursionError,
    ):
        app.error(
            "Hold. Check watch-specific databases, complete product IDs, private budgets, timestamps and source freshness."
        )
