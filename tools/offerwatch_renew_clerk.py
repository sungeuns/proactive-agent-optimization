"""Local KR single-item seller ledger. Pipe a fresh WP-CLI sample into init or collect."""

import argparse
import json
import os
import re
import sqlite3
import stat
import sys
import time
from pathlib import Path

HEADER = "shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms"
LIMIT = 20000


def need(test):
    if not test:
        raise ValueError("hold")


def check(row, at=None):
    need(type(row) is list and len(row) == 8)
    shop, sku, zone, t, unit, fee, ok, end = row
    for label in (shop, sku):
        need(
            type(label) is str
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,47}", label)
        )
    need(type(zone) is str and re.fullmatch("[0-9]{5}", zone))
    need(all(type(n) is int for n in row[3:]))
    need(0 < t < end < 4102444800000 and 1000 < end - t <= 30000)
    need(0 < unit < 10**10 and 0 <= fee < 10**10 and ok in (0, 1))
    if at is not None:
        need(t <= at and at + 1000 < end)


def db_path(file, create):
    path = Path(file).absolute()
    parent = path.parent.stat()
    need(
        path == path.resolve()
        and parent.st_uid == os.getuid()
        and stat.S_IMODE(parent.st_mode) == 0o700
    )
    if create:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
    info = path.lstat()
    need(
        info.st_uid == os.getuid()
        and stat.S_IMODE(info.st_mode) == 0o600
        and stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
    )
    return path.as_uri()


def packet(raw, at):
    need(type(raw) is bytes and len(raw) <= 512 and raw.endswith(b"\n"))
    sample = json.loads(raw)
    check(sample, at)
    need((json.dumps(sample, separators=(",", ":")) + "\n").encode() == raw)
    return sample


def ledger(file, action, raw=None):
    """A failed collection stops the series instead of silently splicing a gap."""
    need(action in ("init", "collect", "export"))
    writing = action != "export"
    uri = db_path(file, action == "init")
    db = sqlite3.connect(
        uri + ("?mode=rw" if writing else "?mode=ro"),
        uri=True,
        isolation_level=None,
        timeout=5,
    )
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN IMMEDIATE" if writing else "BEGIN")
        if action == "init":
            db.execute(
                "CREATE TABLE history(rev INTEGER PRIMARY KEY,sample TEXT NOT NULL)"
            )
            db.execute("CREATE TABLE stopped(code INTEGER PRIMARY KEY)")
        need(not db.execute("SELECT 1 FROM stopped").fetchone())
        rows = []
        for n, text in db.execute(
            "SELECT rev,sample FROM history ORDER BY rev LIMIT 20001"
        ):
            need(n == len(rows) + 1 and n <= LIMIT)
            row = json.loads(text)
            check(row)
            need(not rows or (row[:3] == rows[0][:3] and row[3] > rows[-1][3]))
            rows.append(row)
        at = time.time_ns() // 1_000_000
        if writing:
            try:
                sample = packet(raw, at)
                need(action == "init" or rows)
                if not rows or sample != rows[-1]:
                    need(len(rows) < LIMIT)
                    need(
                        not rows
                        or (sample[:3] == rows[0][:3] and sample[3] > rows[-1][3])
                    )
                    rows.append(sample)
                    db.execute(
                        "INSERT INTO history VALUES(?,?)",
                        (len(rows), json.dumps(sample)),
                    )
            except (TypeError, ValueError, RecursionError):
                db.execute("INSERT INTO stopped VALUES(1)")
                db.commit()
                raise ValueError("hold") from None
        need(bool(rows))
        lines = [HEADER]
        for n, row in enumerate(rows, 1):
            lines.append(",".join(map(str, [*row[:3], n, *row[3:]])))
        output = "\n".join(lines) + "\n"
        need(len(output) < 2**22)
        check(rows[-1], time.time_ns() // 1_000_000)
        db.commit()
        return output
    finally:
        db.close()


def main():
    app = argparse.ArgumentParser(description=__doc__)
    app.add_argument("action", choices=("init", "collect", "export"))
    app.add_argument("file", type=Path)
    args = app.parse_args()
    try:
        raw = None if args.action == "export" else sys.stdin.buffer.read(513)
        sys.stdout.buffer.write(ledger(args.file, args.action, raw).encode())
    except (ValueError, OSError, sqlite3.Error, TypeError, RecursionError):
        print("Clerk: hold", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
