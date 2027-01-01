"""Transfer a public FirstBasket board or a suffix as gzip changes."""

import argparse
import json
import sqlite3
import sys
import zlib
from pathlib import Path

from . import offerwatch_renew_firstbasket as book
from . import offerwatch_renew_firstbasket_confirm as confirm
from . import offerwatch_renew_firstrelay_pack as codec

TAG = "offerwatch-basket-changes/1"
DIRECT = "owb/1"
need, watch = book.need, confirm.watch


def positions(doc, after=0):
    part = book.packet(doc, after)
    changes = codec.decompress(codec.write(book.basic(doc), after, "changes"))
    thresholds = [frame[3] for frame in part["frames"]]
    raw = codec.compress(
        [TAG, part.get("base"), thresholds, changes, book.checkpoint(doc)]
    )
    need(len(raw) <= book.MAX)
    return raw


def write(doc, after=0):
    """Choose one complete encoding. For short histories, repeated digests can dominate."""
    indexed = positions(doc, after)
    scope = book.checkpoint(book.cut(doc, after)) if after else book.shape(doc)
    direct = codec.compress(
        [DIRECT, scope, after, doc["frames"][after:], book.checkpoint(doc)]
    )
    return min(indexed, direct, key=len)


def expand(message, old):
    _, scope, start, frames, digest = message
    book.number(start, 129, 0)
    need(type(frames) is list and len(frames) <= 128 - start)
    if old is not None:
        book.validate(old)
    if start:
        need(old is not None and start <= old["to"])
        body = book.cut(old, start) | {"from": start, "base": scope}
    else:
        need(type(scope) is list and len(scope) == 3)
        shop, series, until = scope
        body = {
            "format": book.FORMAT,
            "shop": shop,
            "series": series,
            "until": until,
            "from": 0,
        }
    body.update(to=start + len(frames), frames=frames)
    doc = book.merge(old, body) if old is not None else book.validate(body)
    need(book.checkpoint(doc) == digest)
    return doc


def read(raw, old=None):
    """Verify both relay edits and basket rules, including overlapping editions."""
    message = codec.decompress(raw)
    need(type(message) is list and len(message) == 5)
    if message[0] == DIRECT:
        return expand(message, old)
    tag, base, thresholds, changes, digest = message
    need(tag == TAG and type(changes) is list and len(changes) == 9)
    start = book.number(changes[4], 129, 0)
    end = book.number(changes[5], 129)
    need(type(thresholds) is list and len(thresholds) == end - start)
    if old is not None:
        book.validate(old)
    if start:
        need(old is not None and start <= old["to"])
        need(base == book.checkpoint(book.cut(old, start)))
        frames = old["frames"][:start]
    else:
        need(base is None)
        frames = []
    prior = book.basic(old) if old is not None else None
    relay = codec.read(codec.compress(changes), prior)
    for threshold, (seq, at, fee, edits) in zip(
        thresholds, relay["frames"][start:], strict=True
    ):
        frames.append([seq, at, fee, threshold, edits])
    doc = relay | {"format": book.FORMAT, "frames": frames}
    # An overlapping suffix can rewrite a known threshold without changing a relay edit.
    if old is None:
        book.validate(doc)
    else:
        book.merge(old, doc)
    need(book.checkpoint(doc) == digest)
    return doc


def main():
    if sys.argv[1:2] in (["-h"], ["--help"]):
        print("Use pack or sync for gzip changes. Run COMMAND --help for options.")
    if sys.argv[1:2] not in (["pack"], ["sync"]):
        return confirm.main()
    p = argparse.ArgumentParser(description=__doc__)
    cmd = p.add_subparsers(dest="op", required=True)
    pack = cmd.add_parser("pack")
    pack.add_argument("--board", required=True, type=Path)
    pack.add_argument("--after", type=int, default=0)
    sync = cmd.add_parser("sync")
    sync.add_argument("--db", required=True, type=Path)
    sync.add_argument(
        "--file", type=Path, help="Read gzip from a file instead of stdin"
    )
    args = p.parse_args()
    try:
        if args.op == "pack":
            doc, _ = confirm.cli.market.read(args.board)
            sys.stdout.buffer.write(write(doc, args.after))
            return 0
        state = watch.load(args.db)
        if not state["active"]:
            print('{"action":"cancelled"}')
            return 0
        if args.file:
            need(args.file.is_file() and not args.file.is_symlink())
            with args.file.open("rb") as stream:
                raw = stream.read(book.MAX + 1)
        else:
            raw = sys.stdin.buffer.read(book.MAX + 1)
        board = read(raw, state["board"])
        print(json.dumps(watch.receive(args.db, board)))
    except (
        OSError,
        ValueError,
        EOFError,
        TypeError,
        IndexError,
        KeyError,
        sqlite3.Error,
        OverflowError,
        RecursionError,
        zlib.error,
    ):
        print(
            '{"action":"hold","error":"check public history and local watch"}',
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
