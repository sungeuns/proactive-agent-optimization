"""Publish a liveness signal and a bounded-age price list for one local test shop."""

import argparse
import http.client
import json
import os
import re
import secrets
import stat
import tempfile
import time
from pathlib import Path

from . import board, publish_board, woo_watch
from .board import require

NAME = "offerwatch-pulse.json"
FILES = {NAME, board.NAME, "offerwatch-board.html", "offerwatch-board.txt"}
INTERVAL = 2
AUDIT = 300
TRAIL_AUDIT = 90
MAX_ROWS = 16
ERRORS = (
    OSError,
    ValueError,
    TypeError,
    KeyError,
    AttributeError,
    IndexError,
    OverflowError,
    RecursionError,
    http.client.HTTPException,
)


def dedicated(private, public):
    for path in (private, public):
        require(path.is_dir() and path.resolve() == path.absolute())
    a, b = private.resolve(), public.resolve()
    require(a != b and a not in b.parents and b not in a.parents)
    require(
        all(
            p.name in FILES
            and not p.is_symlink()
            and p.is_file()
            and p.stat().st_nlink == 1
            for p in b.iterdir()
        )
    )


def marker(folder, now):
    path = folder / "pulse.json"
    require(
        folder.resolve() == folder.absolute()
        and stat.S_IMODE(folder.stat().st_mode) == 0o700
    )
    info = path.lstat()
    require(
        stat.S_ISREG(info.st_mode)
        and stat.S_IMODE(info.st_mode) == 0o600
        and info.st_nlink == 1
        and info.st_size <= 4096
    )
    value = woo_watch.load(path)
    require(
        isinstance(value, dict)
        and set(value) == {"version", "at", "until", "ids", "next", "tag"}
    )
    require(
        value["version"] == "ow-pulse-1"
        and isinstance(value["tag"], str)
        and re.fullmatch("[0-9a-f]{32}", value["tag"])
    )
    require(all(type(value[k]) is int for k in ("at", "until", "next")))
    require(0 < value["at"] <= now < value["until"] <= value["at"] + 86400)
    require(value["next"] == 0 or value["at"] < value["next"] <= 10**12)
    ids = value["ids"]
    require(
        isinstance(ids, list)
        and 1 <= len(ids) <= 100
        and all(type(i) is int and 0 < i < 10**12 for i in ids)
        and ids == sorted(set(ids))
    )
    return value


def emit(folder, data):
    require(folder.is_dir() and folder.resolve() == folder.absolute())
    dest = folder / NAME
    require(not dest.is_symlink() and (not dest.exists() or dest.is_file()))
    with tempfile.NamedTemporaryFile(
        dir=folder, prefix=".pulse-", delete=False
    ) as stream:
        path = Path(stream.name)
        try:
            stream.write(board.encode(data))
            stream.close()
            path.chmod(0o644)
            os.replace(path, dest)
        finally:
            path.unlink(missing_ok=True)


def signal(value, now):
    require(0 <= now - value["read"] < AUDIT)
    return {
        "format": "ow-signal-1",
        "origin": value["origin"],
        "tag": value["tag"],
        "at": now,
        "read": value["read"],
    }


def changed_rows(old, fresh):
    """Only forward a complete one-step transition. Never publish removed rows."""
    reset = {"from": None, "rows": []}
    if not old or old["origin"] != fresh["origin"] or old["format"] != fresh["format"]:
        return reset
    previous = {row[0]: row for row in old["rows"]}
    current = {row[0]: row for row in fresh["rows"]}
    if previous.keys() != current.keys():
        return reset
    changed = [row for key, row in current.items() if row != previous[key]]
    if not 1 <= len(changed) <= MAX_ROWS:
        return reset
    return {"from": old["tag"], "rows": changed}


def bridge(previous, current, fresh):
    """Optionally cover two changes within a minute using current, visible rows only."""
    if not previous or not current["from"]:
        return current
    observed, last = previous
    if not last["from"] or not 0 <= fresh["read"] - observed < 60:
        return current
    keys = {r[0] for r in last["rows"] + current["rows"]}
    if len(keys) > MAX_ROWS:
        return current
    rows = [r for r in fresh["rows"] if r[0] in keys]
    require(len(rows) == len(keys))
    return {**current, "via": last["from"], "rows": rows}


class Publisher:
    def __init__(self, private, public, read, *, changes=False):
        dedicated(private, public)
        self.private, self.public, self.read = private, public, read
        self.last = self.value = None
        self.audit = 0
        self.sent = None
        self.changes = changes
        self.delta = None
        self.previous = None
        self.priority = set()
        self.period = TRAIL_AUDIT if changes else AUDIT

    def pause(self):
        if self.sent is not False:
            emit(self.public, {})
            self.sent = False

    def tick(self):
        """Use a new public tag iff published facts differ. Never echo a private tag."""
        try:
            return self.update()
        except ERRORS:
            self.last = None
            self.pause()
            raise

    def update(self):
        now = int(time.time())
        before = marker(self.private, now)
        boundary = before["next"]
        if (boundary and now - 1 < boundary <= now + 90) or before["until"] - now < 65:
            self.pause()
            return "edge"
        if (
            before != self.last
            or now >= self.audit
            or now < self.value["read"]
            or (boundary and boundary <= now)
        ):
            self.pause()
            fresh = self.read(",".join(map(str, before["ids"])))
            now = int(time.time())
            if (
                marker(self.private, now) != before
                or before["until"] - now < 65
                or (boundary and boundary <= now + 90)
            ):
                self.last = None
                return "retry"
            require(
                all(
                    r[0] in before["ids"] and r[4] <= before["until"]
                    for r in fresh["rows"]
                )
            )
            same = self.value and all(
                fresh[k] == self.value[k] for k in ("origin", "format", "rows")
            )
            fresh["tag"] = self.value["tag"] if same else secrets.token_hex(16)
            if self.changes:
                if not same:
                    old = {r[0]: r for r in self.value["rows"]} if self.value else {}
                    priority = {r[0] for r in fresh["rows"] if r != old.get(r[0])}
                    step = changed_rows(self.value, fresh)
                    delta = bridge(self.previous, step, fresh)
                else:
                    priority = self.priority
                    delta = self.delta
                publish_board.replace(self.public, fresh, priority=priority)
                if not same:
                    self.previous = (fresh["read"], step)
                self.priority, self.delta = priority, delta
            else:
                publish_board.replace(self.public, fresh)
            self.last, self.value = before, fresh
            self.audit = fresh["read"] + self.period
            action = "audit" if same else "refresh"
        else:
            action = "quiet"
        now = int(time.time())
        if (
            marker(self.private, now) != before
            or before["until"] - now < 65
            or (boundary and boundary <= now + 90)
        ):
            self.last = None
            self.pause()
            return "retry"
        report = signal(self.value, now)
        if self.changes:
            require(now - self.value["read"] < TRAIL_AUDIT)
            report.update(self.delta, format="ow-trail-1")
        emit(self.public, report)
        self.sent = True
        return action


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(
            2,
            "Expected a local test host, private marker directory and dedicated output directory.\n",
        )


def main():
    cli = Parser(description=__doc__, allow_abbrev=False)
    cli.add_argument("host", help="TLS name, always connects to 127.0.0.1")
    cli.add_argument(
        "private", type=Path, help="private 0700 directory containing pulse.json"
    )
    cli.add_argument(
        "public", type=Path, help="dedicated output folder for four offerwatch files"
    )
    cli.add_argument("--port", type=int, default=443)
    cli.add_argument("--ca", type=Path)
    cli.add_argument(
        "--changes",
        action="store_true",
        help="include up to 16 changed rows, audit every 90 seconds",
    )
    cli.add_argument(
        "--rounds", type=int, default=1, help="1 to 1800 ticks, two seconds apart"
    )
    args = cli.parse_args()
    if not 1 <= args.rounds <= 1800:
        cli.error("rounds")
    try:
        worker = Publisher(
            args.private,
            args.public,
            lambda ids: publish_board.read_once(args.host, ids, args.port, args.ca),
            changes=args.changes,
        )
        for n in range(args.rounds):
            start = time.monotonic()
            try:
                result = worker.tick()
            except ERRORS:
                result = "unavailable"
            print(json.dumps({"round": n + 1, "state": result}), flush=True)
            if n + 1 < args.rounds:
                time.sleep(max(0, INTERVAL - (time.monotonic() - start)))
        if result in ("unavailable", "retry", "edge"):
            cli.exit(
                1,
                "Final signal unavailable. Check approval, schedule and local test store.\n",
            )
    except ERRORS:
        cli.error("input")


if __name__ == "__main__":
    main()
