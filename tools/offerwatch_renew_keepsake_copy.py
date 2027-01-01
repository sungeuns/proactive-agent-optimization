"""Backup and read a local seller summary against a separately obtained live quote."""

import argparse
import os
import runpy
import sqlite3
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_keepsake as side
else:
    side = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("keep.py"))))

need = side.need
u = side.u


def clock():
    return time.time_ns() // 1000000


def checked(db, marker, csv, latest, *, now=None):
    """Never relabel an old backup with caller-supplied timestamps."""
    raw = u.read(csv)
    last = u.read(latest)
    head = u.read(marker)
    start = clock() if now is None else now
    issued = u.current(u.catalog(raw), last, start)
    until = u.unpack(last)["until"]
    packet = side.restore(db, head, raw, issued, until)
    need(u.read(latest) == last and u.read(marker) == head and u.read(csv) == raw)
    stop = clock() if now is None else now
    need(start <= stop < until)
    return packet


def backup(db, marker, csv, latest, target, *, now=None):
    """Snapshot with SQLite, validate the closed copy and publish a new file only."""
    target = Path(target).absolute()
    need(not target.exists() and not target.is_symlink())
    expected = checked(db, marker, csv, latest, now=now)
    deadline = time.monotonic() + 10

    def progress(code, remaining, total):
        need(time.monotonic() < deadline)

    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        copy = Path(tmp) / "copy.db"
        with (
            closing(side.connect(db, "ro")) as source,
            closing(side.connect(copy, "rwc")) as dest,
        ):
            source.backup(dest, pages=64, progress=progress, sleep=0.01)
            need(dest.execute("PRAGMA journal_mode=DELETE").fetchone() == ("delete",))
            need(dest.execute("PRAGMA quick_check").fetchall() == [("ok",)])
        copy.chmod(0o600)
        need(expected == checked(copy, marker, csv, latest, now=now))
        need(expected == checked(db, marker, csv, latest, now=now))
        os.link(copy, target)
    return side.feed.marker(expected)


def main():
    ap = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    subs = ap.add_subparsers(dest="op", required=True)
    for op in ("copy", "read"):
        cmd = subs.add_parser(op, allow_abbrev=False)
        for key in ("db", "marker", "csv", "latest"):
            cmd.add_argument(key, type=Path)
        if op == "copy":
            cmd.add_argument("target", type=Path)
    args = vars(ap.parse_args())
    op = args.pop("op")
    try:
        data = (backup if op == "copy" else checked)(**args)
        sys.stdout.buffer.write(data)
    except (
        ValueError,
        OSError,
        TypeError,
        KeyError,
        OverflowError,
        RecursionError,
        sqlite3.Error,
    ):
        ap.error(
            "현재 가격표, 최신 확인 자료, 보조 장부와 사본 경로를 확인하세요. 이전 판 사용을 보류하세요."
        )


if __name__ == "__main__":
    main()
