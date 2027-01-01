"""Offline cart rechecks for a trusted local host. Nothing is sent or displayed."""

import argparse
import re
import sqlite3
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from . import lantern_latch_pulse_gap as gap
from . import lantern_latch_pulse_gap_board as board
from . import lantern_latch_pulse_gap_compare as trial
from . import lantern_latch_pulse_gap_events as journal
from . import lantern_latch_pulse_gap_fit as fit
from . import lantern_latch_pulse_gap_rhythm as rhythm

p, need = gap.p, gap.need
EXAMPLE_CAPS = dict.fromkeys(("BOOK", "TEA", "BAG", "MUG"), 100000)


def examples():
    # A return to the enrollment price, an ended opportunity, a longer gap,
    # and a final unmissed drop. Totals below include shipping.
    paths = {
        "BOOK": (99, 110, 99, 99, 99),
        "TEA": (110, 99, 99, 110, 110),
        "BAG": (110, 99, 99, 99, 99),
        "MUG": (110, 110, 110, 110, 99),
    }
    for day in range(1, 6):
        when = f"2025-01-{day:02}T09:00:00+09:00"
        yield (
            "id,price,shipping,availability,observed_at\n"
            + "".join(
                f"{key},{values[day - 1] * 1000 - 4000} KRW,KR:::4000 KRW,in_stock,{when}\n"
                for key, values in paths.items()
            )
        ).encode()


def example_changes():
    """The six price changes represented by the five example observations."""
    return (
        journal.HEADER
        + b"""
1,2025-01-02T09:00:00+09:00,BOOK,99000 KRW,110000 KRW
2,2025-01-02T09:00:00+09:00,TEA,110000 KRW,99000 KRW
3,2025-01-02T09:00:00+09:00,BAG,110000 KRW,99000 KRW
4,2025-01-03T09:00:00+09:00,BOOK,110000 KRW,99000 KRW
5,2025-01-04T09:00:00+09:00,TEA,99000 KRW,110000 KRW
6,2025-01-05T09:00:00+09:00,MUG,110000 KRW,99000 KRW
"""
    )


def demo():
    """Two private limits consume the same summary with different outcomes."""
    rows = list(examples())
    left = gap.build("shop", 1, rows[:3])
    right = gap.build("shop", 3, rows[2:])
    blob = gap.merge([left, right])
    need(blob == gap.build("shop", 1, rows))
    need(blob == journal.build("shop", 1, 6, rows[0], example_changes(), rows[-1]))
    opening, final = (gap.local._read(row)[1] for row in (rows[0], rows[-1]))
    current = sorted(
        k for k, cap in EXAMPLE_CAPS.items() if opening[k] > cap >= final[k]
    )
    with TemporaryDirectory() as tmp:
        outputs = {}
        for limit in (100000, 112000):
            path = Path(tmp).resolve() / str(limit)
            gap.enroll(path, "shop", 1, dict.fromkeys(EXAMPLE_CAPS, limit), rows[0])
            result = gap.review(path, 5, blob)
            again = gap.review(path, 5, blob)
            need(again["new"] == [] and again["pending"] == result["pending"])
            saved = gap.status(path)
            if saved["pending"]:
                gap.ack(path, 5, saved["receipt"])
            need(not gap.status(path)["pending"])
            outputs[str(limit)] = result["new"]
    return {
        "status": "demo",
        "through": 5,
        "current_only_100000": current,
        "recheck": outputs,
        "public_bytes": len(blob),
        "sent": False,
        "may_display": False,
    }


def sync_demo():
    """Two devices independently resume one shared file and retry its last read."""
    rows = list(examples())
    first = gap.build("shop", 1, rows[:3]) + b"\n"
    full = first + gap.build("shop", 3, rows[2:]) + b"\n"
    token = board.seal(full)
    with TemporaryDirectory() as folder:
        early, late = (Path(folder).resolve() / name for name in ("early", "late"))
        for device in (early, late):
            gap.enroll(device, "shop", 1, EXAMPLE_CAPS, rows[0])
        opening = board.sync(early, board.seal(first), first)
        start = board.cursor(early)["offset"]
        update = board.sync(early, token, full[start:], start)
        back = board.sync(late, token, full)
        retry = board.sync(early, token, full)
        need(retry == update | {"status": "duplicate", "new": []})
        need(sorted(back["pending"]) == sorted(update["pending"]))
        return {
            "status": "sync-demo",
            "first": opening["new"],
            "new_after_resume": update["new"],
            "still_active": sorted(update["pending"]),
            "after_long_absence": back["new"],
            "retry": retry["status"],
            "full_bytes": len(full),
            "resumed_bytes": len(full) - start,
            "sent": False,
            "may_display": False,
        }


def _seq(token):
    need(re.fullmatch(r"[1-9][0-9]{0,11}", token))
    return int(token)


def _journal(args):
    need(re.fullmatch(r"0|[1-9][0-9]{0,5}", args.count))
    count = int(args.count)
    need(count <= journal.MAX_ROWS)
    return (
        count,
        _file(args.opening, p.importer.LIMIT),
        _file(args.journal, journal.MAX_BYTES),
        _file(args.closing, p.importer.LIMIT),
    )


def _file(name, maximum):
    with Path(name).open("rb") as stream:
        raw = stream.read(maximum + 1)
    need(0 < len(raw) <= maximum)
    return raw


def _emit(raw):
    sys.stdout.buffer.write(raw + b"\n")
    sys.stdout.buffer.flush()


def _listen(device):
    # EOF between frames is normal. No partial frame is ever submitted.
    while line := sys.stdin.buffer.readline(gap.MAX_JSON + 15):
        need(line.endswith(b"\n") and line.count(b"\t") == 1)
        through, blob = line[:-1].split(b"\t")
        result = gap.review(device, _seq(through.decode("ascii")), blob)
        _emit(p.encode(result))
        if result["status"] == "withdrawn":
            break


def _run(args):
    name = args.command
    if name == "demo":
        return demo()
    if name == "sync-demo":
        return sync_demo()
    if name in ("compare", "compare-demo", "fit", "fit-demo"):
        for value in (
            args.delay,
            getattr(args, "wait", "0"),
            getattr(args, "bundle", "0"),
        ):
            need(re.fullmatch(r"0|[1-9][0-9]{0,4}", value))
        if name.endswith("-demo"):
            inputs = trial.example()
        else:
            caps = p.parse(_file(args.budgets, gap.MAX_JSON))
            inputs = (*_journal(args), caps)
        if name in ("fit", "fit-demo"):
            result = fit.fit(*inputs, delay=int(args.delay), limit=_seq(args.limit))
            if args.brief:
                return {
                    key: result[key]
                    for key in (
                        "status",
                        "reason",
                        "observed_reason",
                        "scheduled",
                        "sent",
                        "may_display",
                    )
                }
            return result
        return trial.compare(
            *inputs, delay=int(args.delay), wait=int(args.wait), bundle=int(args.bundle)
        )
    if name == "hours":
        caps = (
            p.parse(_file(args.budgets, gap.MAX_JSON))
            if args.budgets is not None
            else None
        )
        need(args.budgets is None or caps is not None)
        return rhythm.hours(_seq(args.daily), *_journal(args), caps=caps)
    if name == "hours-demo":
        rows = list(examples())
        return rhythm.hours(1, 6, rows[0], example_changes(), rows[-1])
    device = args.device
    if name == "cursor":
        return board.cursor(device)
    if name == "sync":
        offset = _seq(args.offset) if args.offset is not None else None
        return board.sync(
            device, args.token, sys.stdin.buffer.read(board.MAX_BYTES + 1), offset
        )
    if name == "enroll":
        return gap.enroll(
            device,
            args.series,
            _seq(args.seq),
            p.parse(_file(args.budgets, gap.MAX_JSON)),
            _file(args.csv, p.importer.LIMIT),
        )
    if name == "review":
        return gap.review(
            device, _seq(args.through), sys.stdin.buffer.read(gap.MAX_JSON + 1)
        )
    if name == "status":
        return gap.status(device)
    if name == "ack":
        raw = sys.stdin.buffer.read(34)
        return gap.ack(
            device, _seq(args.through), raw.removesuffix(b"\n").decode("ascii")
        )
    need(name == "withdraw")
    return gap.withdraw(device)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="command")
    for command, fields, help_text in (
        ("demo", "", "compare two watches on synthetic sheets"),
        ("sync-demo", "", "replay a shared file on two offline devices"),
        ("hours-demo", "", "try a daily lookup time based on past price drops"),
        (
            "hours",
            "daily count opening journal closing",
            "suggest 1, 2 or 4 evenly spaced daily checks from prior changes",
        ),
        (
            "compare-demo",
            "",
            "compare seven historical schedules on 35 days of sample prices",
        ),
        (
            "compare",
            "count opening journal closing budgets",
            "replay the last week of a 35-day KST journal with private budgets",
        ),
        (
            "fit-demo",
            "",
            "check a four-week decision against the following week of sample prices",
        ),
        (
            "fit",
            "count opening journal closing budgets",
            "audit 60-minute seller batches against hourly and three-hour checks",
        ),
        ("build", "series first", "publish at least two consecutive sheets"),
        (
            "events",
            "series first count opening journal closing",
            "publish two exports and a counted journal of changed product totals",
        ),
        ("merge", "", "combine adjacent summaries with a shared boundary"),
        ("enroll", "device series seq budgets csv", "register a private watch"),
        ("review", "device through", "read one public summary on stdin"),
        (
            "seal",
            "file",
            "derive a current token at the source of a complete summary file",
        ),
        ("cursor", "device", "read the last committed file token and next byte offset"),
        (
            "sync",
            "device token",
            "verify a whole shared file or its exact continuation from stdin",
        ),
        ("status", "device", "read committed private work"),
        ("ack", "device through", "read one private receipt on stdin"),
        ("withdraw", "device", "permanently close this device file"),
        ("listen", "device", "read lines of expected ordinal, tab, summary on stdin"),
    ):
        sub = commands.add_parser(command, help=help_text)
        for field in fields.split():
            sub.add_argument(field)
        if command in ("compare", "compare-demo", "fit", "fit-demo"):
            sub.allow_abbrev = False
            sub.add_argument(
                "--delay",
                default="0",
                help="simulated signal delay in seconds, from 0 to 86400",
            )
        if command in ("fit", "fit-demo"):
            sub.add_argument(
                "--limit",
                default="14",
                help="extra checks per week per subscription, 14, 28 or 56",
            )
            output = sub.add_mutually_exclusive_group()
            output.add_argument(
                "--brief",
                action="store_true",
                help="return reason codes without item or count details",
            )
            output.add_argument(
                "--html",
                action="store_true",
                help="write a private Korean report to stdout",
            )
        if command in ("compare", "compare-demo"):
            sub.add_argument(
                "--wait",
                default="0",
                help="only for weekly, group arrivals for this many seconds, 0 to 86400",
            )
            sub.add_argument(
                "--bundle",
                default="3600",
                help="only for packet, group seller drops for this many seconds, 0 to 86400",
            )
        if command == "hours":
            sub.allow_abbrev = False
            sub.add_argument(
                "--budgets",
                help="private limits for a local analysis of observed crossings",
            )
        if command == "sync":
            sub.add_argument(
                "offset", nargs="?", help="first new byte, omitted for full input"
            )
        if command in ("build", "merge"):
            sub.add_argument("files", nargs="+")
    args = parser.parse_args()
    try:
        if args.command == "seal":
            _emit(board.seal(_file(args.file, board.MAX_BYTES)).encode("ascii"))
        elif getattr(args, "html", False):
            from . import lantern_latch_pulse_gap_fit_view as view

            _emit(view.render(_run(args), sample=args.command == "fit-demo"))
        elif args.command == "listen":
            _listen(args.device)
        elif args.command == "events":
            _emit(journal.build(args.series, _seq(args.first), *_journal(args)))
        elif args.command == "build":
            raws = (_file(path, p.importer.LIMIT) for path in args.files)
            _emit(gap.build(args.series, _seq(args.first), raws))
        elif args.command == "merge":
            _emit(gap.merge(_file(path, gap.MAX_JSON) for path in args.files))
        else:
            _emit(p.encode(_run(args)))
    except (ValueError, OSError, sqlite3.Error, RecursionError, OverflowError):
        parser.exit(2, "Hold this input. Check the source, range and device.\n")


if __name__ == "__main__":
    main()
