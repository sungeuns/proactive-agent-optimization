"""Expose exactly one operator-selected LotSync snapshot on local MCP stdio."""

import json
import os
import stat
import sys
from pathlib import Path

from tools import offerwatch_catch_origin_mcp as origin
from tools import offerwatch_renew_lotsync as sync

URI = origin.URI
ERRORS = (*origin.ERRORS, RecursionError)
check = sync.check


def load(path, shop, skus):
    check(path.resolve(strict=True) == path)
    info = path.lstat()
    check(
        stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
        and 0 < info.st_size <= sync.lot.base.LIMIT
    )
    stamp = origin.signature(info)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        check(origin.signature(os.fstat(fd)) == stamp)
        with os.fdopen(fd, "rb", closefd=False) as stream:
            data = stream.read(info.st_size + 1)
        check(len(data) == info.st_size)
        check(origin.signature(os.fstat(fd)) == origin.signature(path.lstat()) == stamp)
    finally:
        os.close(fd)
    message = sync.lot.base.parse(data)
    sync.validate(message, shop, skus)
    return message, stamp


class Session(origin.Session):
    def __init__(self, path, shop, skus):
        path = Path(path)
        check(path.is_absolute() and ".." not in path.parts)
        self.shop, self.skus = sync.scope(shop, skus)
        self.current = None
        self.valid = False
        self.at = 0
        super().__init__(path)

    def invalidate(self):
        if self.valid:
            self.at += 1
            self.valid = False

    def read(self):
        try:
            message, stamp = load(self.path, self.shop, self.skus)
            old = self.current
            if old is not None:
                if message["seq"] == old["seq"]:
                    check(
                        message["menu"] == old["menu"]
                        and message["observed"] >= old["observed"]
                    )
                else:
                    check(
                        message["seq"] > old["seq"]
                        and message["observed"] > old["observed"]
                    )
        except ERRORS as exc:
            self.invalidate()
            raise ValueError("Snapshot unavailable") from exc
        # A fresh read of unchanged content renews observed time without waking listeners.
        if not self.valid or message["seq"] != old["seq"]:
            self.at += 1
        self.current, self.stamp, self.valid = message, stamp, True
        return origin.board.encode(message).decode("ascii")

    def updates(self):
        if not self.listeners:
            return []
        try:
            if not self.valid or origin.signature(self.path.lstat()) != self.stamp:
                self.read()
        except ERRORS:
            self.invalidate()
        result = []
        for key, seen in self.listeners.items():
            if seen < self.at:
                self.listeners[key] = self.at
                result.append(
                    origin.notice("notifications/resources/updated", key, uri=URI)
                )
        return result


def main(args=None):
    args = sys.argv[1:] if args is None else args
    try:
        if args[:1] == ["serve"]:
            _, path, shop, q, s = args
            check(hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_NONBLOCK"))
            origin.serve(
                Session(path, shop, [q, s]), sys.stdin.buffer, sys.stdout.buffer
            )
        else:
            for item in sync.stream(args, sys.stdin.buffer):
                print(json.dumps(item, separators=(",", ":")), flush=True)
    except ERRORS:
        print("hold", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
