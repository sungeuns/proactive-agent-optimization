"""Offline OfferWatch Latch lab. No messages sent or permission to display.

Run with Python 3.11+ on Linux. The demo uses a temporary SQLite inbox.
"""

import argparse
import sqlite3
import sys
import zipfile
from io import BytesIO
from pathlib import Path

KIT = "OfferWatch-Latch"
MAX_PRODUCTS = 2000
MAX_LINE = 2048


def records(stream, *, private=False):
    """Read bounded canonical feed records. A single watch.json may omit LF."""
    from tools.lantern_latch_snapshot import f

    seen = set()
    while line := stream.readline(MAX_LINE + 1):
        f.need(len(seen) < MAX_PRODUCTS and len(line) <= MAX_LINE)
        f.need(line.endswith(b"\n") or (private and not seen))
        raw = line.removesuffix(b"\n")
        row = f.parse(raw)
        f.need(f.encode(row) == raw)
        _, item, sku = f.identity(row)
        f.need(item == 1 and len(sku) <= 50 and sku.lower() not in seen)
        seen.add(sku.lower())
        yield row
    f.need(seen)


def scan(path, stream):
    """Validate every public record before returning any local recheck indices."""
    from tools import lantern_latch_snapshot as snapshot

    f = snapshot.f
    f.need(path.is_file())
    pending = {}
    with path.open("rb") as watches:
        for watch in records(watches, private=True):
            f.fields(watch, f.HEAD + " expected code cap")
            f.positive(watch["expected"])
            f.positive(watch["cap"])
            f.need(watch["seq"] == 1 and watch["code"] == "00000")
            pending[watch["sku"]] = watch

    checked = len(pending)
    anchor = next(iter(pending.values()))
    previous = ""
    rechecks = []
    for count, doc in enumerate(records(stream), 1):
        snapshot.resume.validate(doc)
        sku = doc["sku"]
        f.need(
            previous < sku
            and doc["series"] == anchor["series"]
            and doc["seq"] == anchor["expected"] >= 2
            and doc["first"] == 1
            and len(doc["peaks"]) == 1
        )
        previous = sku
        if sku in pending:
            match = snapshot.inspect(doc, pending.pop(sku))
            if match["origin"] is not None:
                rechecks.append({"sku": sku, "origin": match["origin"]})
    f.need(not pending)
    return {
        "catalog": count,
        "checked": checked,
        "rechecks": rechecks,
        "may_display": False,
    }


def demo(root):
    from tools import lantern_latch_demo as inbox
    from tools import lantern_latch_snapshot as snapshot

    f = snapshot.f
    resume = snapshot.resume

    def table(name):
        doc = resume.read((root / (name + ".json")).read_bytes())
        f.need(doc == resume.read((root / (name + ".html")).read_bytes()))
        return doc

    log = (root / "route.jsonl").read_bytes()
    public = snapshot.publish(BytesIO(log))
    f.need(public == table("public"))
    watch = f.parse((root / "watch.json").read_bytes())
    match = snapshot.inspect(public, watch)

    # A separate store example starts with an existing 99,000 KRW display.
    inside = table("inside")
    active = {"series": "ShopTrial", "item": 10, "sku": "LOC01", "seq": 24}
    screen = {
        str(cap): resume.decide(inside, active, "63122", 99000, cap, 26)
        for cap in (99000, 100000)
    }

    example = f.parse((root / "example.json").read_bytes())
    rows = inbox.replay(example, "63122", 100000)
    withdrawn = inbox.replay(example, "63122", 100000, withdraw=True)

    def count(records, key):
        return sum(row[key] is not None for row in records)

    return {
        "offline": True,
        "may_display": match["may_display"],
        "sent": 0,
        "history": {
            "edits": len(log.splitlines()),
            "origin": match["origin"],
            "result": match["result"],
            "matched_formats": True,
        },
        "screen": screen,
        "replay": {
            "cases": len(rows),
            "first_candidates": count(rows, "first_krw"),
            "new_candidates": count(rows, "new_krw"),
            "after_withdrawal": count(withdrawn, "first_krw")
            + count(withdrawn, "new_krw"),
            # replay calls pending twice for every decision and rejects duplicates.
            "duplicates": 0,
        },
    }


def main():
    base = Path(__file__).parent
    sys.path.insert(0, str(base / KIT))
    from tools import lantern_latch_snapshot as snapshot

    if sys.argv[1:2] == ["follow"]:
        from tools import lantern_latch_continue as follow

        follow.main(sys.argv[2:])
        return
    # Share the bounded readers and error handling of the unpacked commands.
    if len(sys.argv) > 1 and sys.argv[1] in ("check", "publish"):
        snapshot.main()
        return
    parser = argparse.ArgumentParser(
        prog=base.name,
        description=__doc__,
        usage="%(prog)s {demo,scan,check,publish,follow} ...",
        epilog="check watch.json < public.json (or public.html). "
        "publish [--html] < route.jsonl writes only to stdout.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="Replay the embedded examples.")
    commands.add_parser("follow", help="Persist one local watch. See follow --help.")
    batch = commands.add_parser(
        "scan",
        help="Check local watches against catalog.jsonl from stdin.",
        description="scan watches.jsonl < catalog.jsonl (up to 2,000 feed products).",
    )
    batch.add_argument(
        "watches", type=Path, help="Local watches.jsonl or one watch.json."
    )
    args = parser.parse_args()
    try:
        if args.command == "scan":
            report = scan(args.watches, sys.stdin.buffer)
        elif base.is_dir():
            report = demo(base / KIT)
        else:
            with zipfile.ZipFile(base) as package:
                report = demo(zipfile.Path(package, KIT + "/"))
        print(snapshot.f.encode(report).decode("ascii"))
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        RecursionError,
        OverflowError,
        sqlite3.Error,
        zipfile.BadZipFile,
        ImportError,
    ):
        if args.command == "scan":
            parser.error("Hold. Check both files, product IDs, order and revisions.")
        parser.error("Check the original kit, Linux support and temporary storage.")


if __name__ == "__main__":
    main()
