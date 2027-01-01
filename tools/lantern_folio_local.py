"""Export one trusted sale cut or check its pages locally. Never open an external URL."""

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path

if __package__:
    from . import lantern_folio as feed
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import lantern_folio as feed

EXAMPLES = Path(__file__).resolve().parents[1] / "examples/lantern"


def pairs(raw):
    feed.require(type(raw) is bytes and len(raw) <= 640000)
    lines = raw.decode("utf-8-sig").replace("\r\n", "\n").removesuffix("\n").split("\n")
    feed.require(lines.pop(0) == "id,sku" and len(lines) <= feed.MAX_PAGES * feed.CHUNK)
    rows = []
    for line in lines:
        n, sku = line.split(",")
        feed.require(re.fullmatch("[1-9][0-9]{0,15}", n))
        rows.append({"id": int(n), "sku": sku, "on_sale": True})
    return feed.items(rows, feed.MAX_PAGES * feed.CHUNK)


def read_file(path, limit=640000):
    feed.require(path.is_file() and not path.is_symlink())
    with path.open("rb") as f:
        raw = f.read(limit + 1)
    feed.require(len(raw) <= limit)
    return raw


def files(csv, *, shop, stamp, approved, total):
    rows = pairs(csv)
    feed.require(feed.valid(total, 0) and len(rows) == total)
    pages = feed.generate(shop, stamp, rows, approved=approved)
    version = feed.read(pages[0])["version"]
    return {
        **{f"offers/{version}/{i}": raw for i, raw in enumerate(pages, 1)},
        "offers/current": pages[0],
    }


def create(dest, blobs):
    """Build a new local export, writing the current entry only after every numbered page."""
    dest.mkdir(mode=0o700, exist_ok=False)
    for name, raw in blobs.items():
        path = dest / name
        feed.require(path.resolve().is_relative_to(dest.resolve()))
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with path.open("xb") as f:
            f.write(raw)


def inspect(dest, watches, *, shop, now, age, latest=0):
    directory = dest / "offers"
    feed.require(not directory.is_symlink())
    first = read_file(directory / "current", 16384)
    head = feed.read(first)
    feed.require(type(head) is dict and head.get("shop") == feed.key(shop))
    version = head.get("version")
    feed.require(type(version) is str and re.fullmatch("[a-f0-9]{64}", version))
    count = head.get("total")
    feed.require(feed.valid(count, 0) and count <= feed.CHUNK * feed.MAX_PAGES)
    root = directory / version
    feed.require(not root.is_symlink())
    pages = [first] + [
        read_file(root / str(n), 16384) for n in range(2, (count + 99) // 100 + 1)
    ]
    rows = feed.collect(pages, shop=shop, now=now, age=age, latest=latest)
    allowed = {r["id"]: r["sku"] for r in pairs(watches)}
    return {
        "stamp": head["stamp"],
        "pages": len(pages),
        "total": len(rows),
        "check": feed.matching(rows, allowed),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo")
    create_cmd = commands.add_parser("export")
    create_cmd.add_argument("sale_csv", type=Path)
    create_cmd.add_argument("--approved", action="store_true")
    create_cmd.add_argument("--stamp", type=int, required=True)
    create_cmd.add_argument("--total", type=int, required=True)
    check = commands.add_parser("check")
    check.add_argument("watches", type=Path)
    check.add_argument("--now", type=int, required=True)
    check.add_argument("--age", type=int, required=True)
    check.add_argument("--latest", type=int, default=0)
    for command in (create_cmd, check):
        command.add_argument("--directory", required=True, type=Path)
        command.add_argument("--shop", required=True)
    args = parser.parse_args()
    try:
        if args.command == "demo":
            with tempfile.TemporaryDirectory() as tmp:
                dest = Path(tmp) / "seller"
                create(
                    dest,
                    files(
                        read_file(EXAMPLES / "folio-sale.csv"),
                        shop="demo",
                        stamp=1800000000,
                        total=180,
                        approved=True,
                    ),
                )
                result = inspect(
                    dest,
                    read_file(EXAMPLES / "folio-watched.csv"),
                    shop="demo",
                    now=1800000003,
                    age=10,
                )
        elif args.command == "export":
            batch = files(
                read_file(args.sale_csv),
                shop=args.shop,
                stamp=args.stamp,
                total=args.total,
                approved=args.approved,
            )
            create(args.directory, batch)
            result = {"pages": len(batch) - 1, "total": args.total, "stamp": args.stamp}
        else:
            result = inspect(
                args.directory,
                read_file(args.watches),
                shop=args.shop,
                now=args.now,
                age=args.age,
                latest=args.latest,
            )
    except (OSError, ValueError):
        parser.error(
            "Check input, approval, destination, revision, page count and clock"
        )
    print(json.dumps(result))


if __name__ == "__main__":
    main()
