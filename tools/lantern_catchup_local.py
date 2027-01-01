"""One merchant export and one local agent checkpoint. No network access."""

import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

if __package__:
    from . import lantern_catchup as mirror
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import lantern_catchup as mirror


def read(path):
    mirror.require(path.is_file() and not path.is_symlink())
    with path.open("rb") as f:
        data = f.read(2_000_001)
    mirror.require(0 < len(data) <= 2_000_000)
    return data


def recent(directory):
    try:
        return read(directory / "recent.json")
    except (OSError, ValueError):
        return b""


def number(s):
    mirror.require(re.fullmatch("[1-9][0-9]{0,15}", s) and mirror.integer(int(s)))
    return int(s)


def load(raw, *, private=False):
    lines = raw.decode("utf-8-sig").replace("\r\n", "\n").removesuffix("\n").split("\n")
    mirror.require(lines.pop(0) == ("id,sku" if private else "id,sku,krw"))
    mirror.require(len(lines) <= mirror.MAX)
    rows = []
    for line in lines:
        fields = line.split(",")
        mirror.require(len(fields) == (2 if private else 3))
        rows.append([number(fields[0]), fields[1], 1 if private else number(fields[2])])
    mirror.table(rows)
    return {r[0]: r[1] for r in rows} if private else sorted(rows)


def confirm(edition, reference):
    """Compare complete, same-edition lists from separately obtained sources."""
    return mirror.table(edition) == mirror.table(reference)


def package(cuts, shop, end, stamp, *, approved, ledger=None):
    docs = [load(raw) for raw in cuts]
    if ledger is not None:
        mirror.require(confirm(docs[-1], load(ledger)))
    changes = mirror.publish(shop, end, stamp, docs, approved=approved)
    return {
        "recent.json": changes,
        "current.json": mirror.encode(
            {
                "shop": shop,
                "stamp": stamp,
                "end": end,
                "currency": "KRW",
                "rows": docs[-1],
            }
        ),
    }


def refresh(path, *, shop, watches, now, age, notice, current):
    saved = mirror.snapshot(path, shop)
    mirror.require(saved is not None and mirror.integer(now) and mirror.integer(age, 0))
    version, rows, _ = saved
    target = None
    end = None
    reason = "invalid"
    try:
        doc = mirror.parse(notice, shop=shop, now=now, age=age)
        end = doc["end"]
        reason, target = mirror.restore(rows, version, doc)
    except ValueError:
        pass
    if target is None:
        full = mirror.decode(current())
        mirror.require(
            type(full) is dict
            and set(full) == {"shop", "stamp", "end", "currency", "rows"}
        )
        mirror.require(full["shop"] == shop and full["currency"] == "KRW")
        clock = full["stamp"]
        mirror.require(mirror.integer(clock) and clock <= now <= clock + age)
        mirror.require(
            mirror.integer(full["end"]) and (end is None or full["end"] >= end)
        )
        end = full["end"]
        target = full["rows"]
    mirror.require(end > version)
    jobs = mirror.accept(
        path, shop=shop, seq=end, rows=target, watches=watches, previous=version
    )
    return {"end": end, "route": reason, "check": jobs}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    cmds = p.add_subparsers(dest="cmd", required=True)
    sell = cmds.add_parser("export")
    sell.add_argument("--approved", action="store_true")
    sell.add_argument(
        "--ledger",
        type=Path,
        help="Check a second complete CSV of the same edition before export",
    )
    sell.add_argument("--stamp", type=int, required=True)
    sell.add_argument("--end", type=int, required=True)
    sell.add_argument("files", nargs="+", type=Path)
    init = cmds.add_parser("enroll")
    init.add_argument("baseline", type=Path)
    init.add_argument("--end", type=int, required=True)
    fetch = cmds.add_parser("resume")
    fetch.add_argument("--now", type=int, required=True)
    fetch.add_argument("--age", type=int, required=True)
    pending = cmds.add_parser("pending")
    ack = cmds.add_parser("ack", help="Clear one completed or revoked recheck")
    ack.add_argument("--end", type=int, required=True)
    ack.add_argument("--id", type=int, required=True)
    ack.add_argument("--sku", required=True)
    ack.add_argument("--krw", type=int, required=True)
    for sub in (fetch, pending):
        sub.add_argument("--watches", required=True, type=Path)
    for sub in (init, fetch, pending, ack):
        sub.add_argument("--db", type=Path, required=True)
    for sub in (sell, fetch):
        sub.add_argument("--directory", type=Path, required=True)
    for sub in (sell, init, fetch, pending, ack):
        sub.add_argument("--shop", required=True)
    args = p.parse_args()
    try:
        shop = args.shop
        mirror.require(mirror.label(shop))
        if args.cmd != "export":
            mirror.require(
                not args.db.is_symlink() and (args.cmd == "enroll" or args.db.is_file())
            )
        if args.cmd == "export":
            mirror.require(2 <= len(args.files) <= 33)
            files = package(
                [read(path) for path in args.files],
                shop,
                args.end,
                args.stamp,
                approved=args.approved,
                ledger=read(args.ledger) if args.ledger is not None else None,
            )
            args.directory.mkdir(mode=0o700, exist_ok=False)
            for name in ("current.json", "recent.json"):
                with (args.directory / name).open("xb") as f:
                    f.write(files[name])
            result = {
                "end": args.end,
                "changes": len(mirror.decode(files["recent.json"])["changes"]),
            }
        elif args.cmd == "enroll":
            mirror.require(not args.db.exists())
            mirror.accept(
                args.db,
                shop=shop,
                seq=args.end,
                rows=load(read(args.baseline)),
                previous=None,
                watches={},
            )
            result = {"end": args.end, "check": []}
        elif args.cmd == "ack":
            row = [args.id, args.sku, args.krw]
            mirror.acknowledge(args.db, shop, args.end, [row])
            result = {"end": args.end, "cleared": [row]}
        else:
            watches = load(read(args.watches), private=True)
            if args.cmd == "pending":
                saved = mirror.snapshot(args.db, shop)
                mirror.require(saved is not None)
                result = {"end": saved[0], "check": mirror.pick(saved[2], watches)}
            else:
                result = refresh(
                    args.db,
                    shop=shop,
                    watches=watches,
                    now=args.now,
                    age=args.age,
                    notice=recent(args.directory),
                    current=lambda: read(args.directory / "current.json"),
                )
    except (ValueError, sqlite3.Error, OSError):
        p.error(
            "Check permissions, paths, clock, columns, prior edition and total catalog scope."
        )
    print(json.dumps(result))


if __name__ == "__main__":
    main()
