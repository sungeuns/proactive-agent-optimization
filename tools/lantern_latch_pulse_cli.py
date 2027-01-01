"""Offline change feed. Two separate local databases. No notification or network calls."""

import argparse
import sqlite3
import sys
import tempfile
from pathlib import Path

from . import lantern_latch_pulse as p
from . import lantern_latch_pulse_files as files
from . import lantern_latch_pulse_hybrid as hybrid

DEMO_CAPS = {"COFFEE": 100000, "BOOK": 100000}


def samples():
    for number, (a, b) in enumerate(
        [(4000, 7000), (5001, 4000), (3000, 7000), (4000, 7000), (4000, 7000)], 1
    ):
        yield (
            "id,price,shipping,availability,observed_at\n"
            + "".join(
                f"{key},95000 KRW,KR:::{fee} KRW,in_stock,2026-12-{number:02d}T09:00:00+09:00\n"
                for key, fee in [("COFFEE", a), ("BOOK", b), ("TEA", 6000)]
            )
        ).encode()


def demo():
    with tempfile.TemporaryDirectory() as folder:
        shop, device = (Path(folder) / key for key in ("seller.db", "private.db"))
        docs = [p.publish(shop, "Sample", raw) for raw in samples()]
        p.enroll(device, "Sample", DEMO_CAPS, docs[0], 1)
        batch = p.fetch(shop, 1)
        first = p.sync(device, batch, 5)
        again = p.sync(device, batch, 5)
        p.ack(device, 5)
        replay = p.sync(device, batch, 5)
        return {
            "through": 5,
            "missed_direct_updates": [2, 3, 4],
            "price_changes": [len(step[2]) for step in batch["steps"]],
            "recheck": first["pending"],
            "retry_before_ack": again["pending"],
            "retry_after_ack": replay["pending"],
            "may_display": False,
            "sent": False,
        }


def cart_demo(*, paged=False):
    """Use a simulated clock and carts. No connection or desktop access."""
    from unittest.mock import patch

    from . import lantern_latch_pulse_gate as gate
    from . import lantern_latch_pulse_page as views

    with tempfile.TemporaryDirectory() as folder:
        shop, device = (Path(folder) / key for key in ("seller.db", "private.db"))
        initial, updated, *_ = samples()
        # Both start at 102,000. The next export has two new discounts.
        first = p.publish(shop, "Pair", initial.replace(b":::4000", b":::7000"))
        p.enroll(device, "Pair", DEMO_CAPS, first, 1)
        delta = p.publish(shop, "Pair", updated.replace(b":::5001", b":::3000"))
        pending = p.sync(device, delta, 2)["pending"]
        now = delta["steps"][0][1] + 400
        deadline = now + 4000

        def quote(key, fee):
            stock = fee is not None
            return {
                "at": now - 300,
                "end": now - 10,
                "until": deadline,
                "sku": key,
                "unit": 95000,
                "currency": "KRW",
                "stock": stock,
                "fee": fee,
                "total": 95000 + fee if stock else None,
                "quantity": int(stock),
            }

        simulated = []

        def record(items, limit):
            p.need(now < limit)
            simulated.append(items)
            return True

        def attempt(fee, page=None):
            request = {
                "series": "Pair",
                "through": 2,
                "deadline": deadline,
                "carts": {"BOOK": quote("BOOK", 4000), "COFFEE": quote("COFFEE", fee)},
            }
            if page is not None:
                return views.deliver_page(
                    device, request, record, allowed=lambda: True, page=page, capacity=1
                )
            return gate.deliver(device, request, record, allowed=lambda: True)

        with patch.object(p.f, "now", lambda: now):
            if paged:
                first = attempt(3000, 1)
                retry = attempt(3000, 1)
                saved = views.cursor(device)
                now += 500
                changed = attempt(8000, 2)
                now += 500
                second = attempt(3000, 2)
                return {
                    "first": first,
                    "retry": retry,
                    "saved": saved,
                    "higher_price": changed,
                    "second": second,
                    "simulated": simulated,
                    "sent": False,
                    "may_display": False,
                }
            first_result = attempt(None)
            retry = attempt(None)
            now += 500
            changed = attempt(8000)
            now += 500
            restocked = attempt(3000)
            return {
                "pending": pending,
                "out_of_stock": first_result,
                "retry": retry,
                "higher_price": changed,
                "restocked": restocked,
                "last": attempt(3000),
                "simulated": simulated,
                "sent": False,
                "may_display": False,
            }


def cursor(device):
    with p.locked(device, "agent") as state:
        return {
            "status": "withdrawn" if state.get("closed") else "active",
            "through": state["head"][0],
            "may_display": False,
        }


def usage():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="op", required=True)
    sub.add_parser("demo", help="Rehearse a missed update using temporary local files")
    sub.add_parser("cart-demo", help="Simulate two cart checks, a stockout and a retry")
    sub.add_parser(
        "page-demo", help="Recheck the next item on demand without automatic paging"
    )
    sub.add_parser(
        "time-demo", help="Rehearse different sale end times using private sample files"
    )
    sub.add_parser(
        "local-demo",
        help="Resume after 40 seller observations without a revision argument",
    )
    for op, help_text in (
        (
            "capture",
            "Read a fresh seller CSV/TSV into a dedicated local observation database",
        ),
        (
            "start",
            "Enroll a private device from a trusted local source and budget file",
        ),
        (
            "resume",
            "Read local changes once or poll briefly without acknowledging or displaying any",
        ),
        (
            "ends",
            "Read the exact last published CSV/TSV on stdin and print public sale ends",
        ),
        ("publish", "Seller reads one complete dated CSV/TSV on stdin"),
        ("fetch", "Seller exports all changes after a number, or 0 for enrollment"),
        (
            "enroll",
            "Device saves a baseline from stdin using a private JSON budget map",
        ),
        ("cursor", "Device gives its last applied number without listing its watches"),
        ("catalog", "Seller exports the current table without timing metadata"),
        ("plan", "Choose a trusted current table or the missing interval"),
        ("join", "Enroll from a trusted current table and independent metadata"),
        ("advance", "Supply verified price table or the requested change interval"),
        (
            "sync",
            "Device reads missing changes from stdin, returns private recheck work",
        ),
        ("pull", "Read numbered changes from a local folder after a restart"),
        ("ack", "Device clears the entire handled batch at the given number"),
        ("withdraw", "Device erases its private watch and blocks later sync"),
    ):
        command = sub.add_parser(op, help=help_text)
        command.add_argument("database", type=Path)
        if op in ("start", "resume"):
            command.add_argument("source", type=Path)
        if op in ("publish", "enroll", "join", "advance", "capture", "start", "resume"):
            command.add_argument(
                "series", help="Stable, distinct identifier for one seller catalog"
            )
        if op in ("enroll", "join", "start"):
            command.add_argument("budgets", type=Path)
        if op == "resume":
            command.add_argument("--checks", type=int, default=1)
            command.add_argument("--seconds", type=int, default=5)
        if op in ("resume", "start"):
            command.add_argument(
                "--age", type=int, default=90, help="Maximum source age in seconds"
            )
        if op == "publish":
            command.add_argument(
                "--outbox",
                type=Path,
                help="Existing local directory for numbered public JSON only",
            )
        if op == "pull":
            command.add_argument("folder", type=Path)
        if op in ("sync", "enroll", "pull", "plan", "join", "advance"):
            command.add_argument(
                "expected",
                type=int,
                help="Latest independently verified store revision",
            )
        elif op == "fetch":
            command.add_argument("after", type=int)
            command.add_argument(
                "--compact",
                action="store_true",
                help="Choose the smallest gzip representation",
            )
        elif op == "ack":
            command.add_argument("through", type=int)
        if op in ("advance", "join"):
            command.add_argument(
                "observed",
                type=int,
                help="Independent observation time in Unix milliseconds",
            )
    return parser


def budgets(file):
    p.need(file.is_file())
    with file.open("rb") as stream:
        caps = p.parse(stream.read(196609))
        p.need(stream.tell() <= 196608)
    return caps


def run(args):
    if args.op == "demo":
        return demo()
    if args.op in ("cart-demo", "page-demo"):
        return cart_demo(paged=args.op == "page-demo")
    if args.op == "time-demo":
        from . import lantern_latch_pulse_time_demo

        return lantern_latch_pulse_time_demo.demo()
    if args.op == "local-demo":
        from . import lantern_latch_pulse_local_demo

        return lantern_latch_pulse_local_demo.demo()
    path = args.database
    if args.op in ("capture", "start", "resume"):
        from . import lantern_latch_pulse_local as local

        if args.op == "capture":
            return local.capture(
                path, args.series, sys.stdin.buffer.read(p.importer.LIMIT + 1)
            )
        if args.op == "start":
            return local.enroll(
                path,
                args.source,
                args.series,
                budgets(args.budgets),
                age_ms=args.age * 1000,
            )
        import time

        p.need(1 <= args.checks <= 86400 and 1 <= args.seconds <= 3600)
        for i in range(args.checks):
            if i:
                time.sleep(args.seconds)
            reply = local.follow(path, args.source, args.series, age_ms=args.age * 1000)
            if reply["status"] == "withdrawn" or i == args.checks - 1:
                return reply
            print(p.encode(reply).decode("ascii"), flush=True)
    if args.op == "ends":
        from . import lantern_latch_pulse_time

        doc = lantern_latch_pulse_time.notice(
            path, sys.stdin.buffer.read(p.importer.LIMIT + 1)
        )
        return {"notice": doc, "stamp": p.digest(doc)}
    if args.op == "publish":
        doc = p.publish(path, args.series, sys.stdin.buffer.read(p.importer.LIMIT + 1))
        if args.outbox:
            try:
                return files.save(args.outbox, doc)
            except (OSError, ValueError) as exc:
                raise SystemExit(
                    "Seller DB saved. Public file not confirmed. Check destination and retry the identical export."
                ) from exc
        return doc
    if args.op == "pull":
        return files.pull(path, args.folder, args.expected)
    if args.op == "fetch":
        return p.fetch(path, args.after, compact=args.compact)
    if args.op == "cursor":
        return cursor(path)
    if args.op == "ack":
        return p.ack(path, args.through)
    if args.op == "withdraw":
        return p.withdraw(path)
    if args.op == "catalog":
        return p.fetch(path, 0)["prices"]
    if args.op == "plan":
        return hybrid.plan(path, args.expected)
    doc = p.parse(sys.stdin.buffer.read(p.LIMIT + 1))
    if args.op == "advance":
        p.need(type(doc) is dict)
        return hybrid.advance(path, args.series, args.expected, args.observed, doc)
    if args.op in ("enroll", "join"):
        caps = budgets(args.budgets)
        if args.op == "join":
            return hybrid.read(
                path, args.series, caps, args.expected, args.observed, doc
            )
        return p.enroll(path, args.series, caps, doc, args.expected)
    p.need(args.op == "sync")
    return p.sync(path, doc, args.expected)


def main():
    parser = usage()
    args = parser.parse_args()
    try:
        result = run(args)
        print(p.encode(result).decode("ascii"))
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        OverflowError,
        RecursionError,
        sqlite3.Error,
    ):
        parser.error(
            {
                "capture": "Hold. Check the complete WooCommerce export, source, clock and stable product IDs.",
                "start": "Hold. Use a fresh local source, private budgets and a new device.",
                "resume": "Hold. Check freshness, source identity, permissions and the 32-change window.",
                "ends": "Hold. Use the latest original export from this seller DB, byte for byte.",
                "publish": "Hold. Check the complete catalog, stock, dated KRW price, delivery and shop identity.",
                "fetch": "Hold. Check the seller DB and number. Only the last 32 updates are recoverable.",
                "sync": "Hold. Check the shop and trusted head. Use cursor, then fetch all missing changes.",
                "pull": "Hold. Check the folder, trusted revision and each missing file. No partial offers.",
                "enroll": "Hold. Check the full baseline, shop, trusted revision and local budgets. Use a new DB.",
            }.get(args.op, "Hold. Check the private device, command and revision.")
        )


if __name__ == "__main__":
    main()
