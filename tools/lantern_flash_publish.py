"""Accept a trusted Route stream locally. Publish only checked regional price drops."""

import argparse
import os
import select
import sqlite3
import sys
import time
from contextlib import closing, contextmanager
from itertools import pairwise
from pathlib import Path

if __package__:
    from . import lantern_flash as flash
    from . import lantern_route as route
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import lantern_flash as flash
    import lantern_route as route

need = flash.need
encode = flash.encode


def head(packet):
    s = packet["state"]
    return {
        "series": s["series"],
        "sku": s["sku"],
        "item": s["id"],
        "seq": packet["seq"],
    }


def intervals(previous, current):
    before, after = route.partition(previous), route.partition(current)
    prior, latest = route.prices(previous), route.prices(current)
    bounds = sorted({lo for lo, _, _ in before + after} | {100000})
    pieces = []
    for a, end in pairwise(bounds):
        code = f"{a:05d}"
        old = prior[route.locate(before, code)]
        new = latest[route.locate(after, code)]
        if old <= new:
            continue
        last = f"{end - 1:05d}"
        if pieces and pieces[-1][2:] == [old, new] and int(pieces[-1][1]) + 1 == a:
            pieces[-1][1] = last
        else:
            pieces.append([code, last, old, new])
    return pieces


def compact(previous, packet, stamp):
    prev = previous["state"] if previous else None
    need(packet["seq"] == (previous["seq"] + 1 if previous else 1))
    if previous:
        need(previous["at"] <= packet["at"])
    route.verify(prev, packet, stamp)
    if not packet["receipts"]:
        return None
    state = packet["state"]
    message = head(packet) | {
        "profile": flash.PROFILE,
        "unit": state["unit"],
        "at": packet["at"],
        "checked": min(r["at"] for r in packet["receipts"]),
        "expires": packet["expires"],
        "drops": intervals(prev, state),
    }
    flash.inspect(message)
    need(len(encode(message)) <= flash.MAX)
    return message


@contextmanager
def journal(folder, create=False):
    folder = folder.absolute()
    need(
        folder.resolve() == folder
        and folder.is_dir()
        and not folder.stat().st_mode & 0o077
        and folder.stat().st_uid == os.getuid()
    )
    file = folder / "flash.sqlite"
    if create and not file.exists():
        os.close(os.open(file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    flash.safe(file)
    with closing(sqlite3.connect(file, timeout=0.5)) as db, db:
        if create:
            db.execute(
                "CREATE TABLE IF NOT EXISTS current(id INTEGER PRIMARY KEY,record BLOB,notice BLOB)"
            )
        db.execute("BEGIN IMMEDIATE" if create else "BEGIN")
        yield db


def latest(folder, recover=False):
    with journal(folder) as db:
        row = db.execute("SELECT record,notice FROM current WHERE id=1").fetchone()
        need(row is not None)
        if not recover:
            return head(flash.parse(row[0]))
        if row[1] is not None:
            msg = flash.parse(row[1])
            if msg["checked"] <= flash.now() < msg["expires"]:
                return msg
    return None


def ingest(folder, packet):
    raw = encode(packet)
    need(len(raw) < 32768)
    with journal(folder, True) as db:
        row = db.execute("SELECT record FROM current WHERE id=1").fetchone()
        if row and raw == row[0]:
            return None
        previous = flash.parse(row[0]) if row else None
        message = compact(previous, packet, flash.now())
        db.execute(
            "INSERT OR REPLACE INTO current VALUES(1,?,?)",
            (raw, encode(message) if message else None),
        )
    return message if message and flash.now() < message["expires"] else None


def repeat(folder, original):
    """Never republish an old notice after the local publisher has advanced."""
    candidate = latest(folder, True)
    if candidate == original:
        return candidate
    return None


def relay(folder, reader, wait_ms=0):
    need(type(wait_ms) is int and 0 <= wait_ms <= 1500)
    carry = b""
    due = None
    packet = None
    while True:
        delay = None if due is None else max(0, due - time.monotonic())
        ready, _, _ = select.select([reader], [], [], delay)
        if not ready:
            extra = repeat(folder, packet)
            due = None
            if extra:
                yield extra
            continue
        block = os.read(reader, 32768)
        if not block:
            need(not carry)
            return
        # Incoming data takes priority over a retry even if it is a partial line.
        due = None
        carry += block
        while b"\n" in carry:
            line, carry = carry.split(b"\n", 1)
            need(len(line) + 1 < 32768)
            packet = ingest(folder, flash.parse(line))
            due = None
            if packet:
                if wait_ms and not carry:
                    due = time.monotonic() + wait_ms / 1000
                yield packet
        need(len(carry) < 32768)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("op", choices=["listen", "head", "recover"])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--repeat-ms", type=int, default=0)
    args = parser.parse_args()
    try:
        if args.op == "listen":
            for message in relay(args.folder, sys.stdin.fileno(), args.repeat_ms):
                if flash.now() < message["expires"]:
                    print(encode(message).decode(), flush=True)
        else:
            out = latest(args.folder, args.op == "recover")
            if out:
                print(encode(out).decode())
    except KeyboardInterrupt:
        return
    except (*route.FAILURES, KeyError, TypeError):
        parser.error(
            "Hold. Verify the local publisher, continuous source sequence, folder and check time."
        )


if __name__ == "__main__":
    main()
