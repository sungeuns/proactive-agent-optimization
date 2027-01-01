"""One public FirstWindow JSON resource over local MCP stdio. No private state."""

import os
import stat
import sys
from pathlib import Path

from tools import offerwatch_catch_origin_mcp as origin
from tools import offerwatch_renew_firstwindow_signal as signal

URI = origin.URI
LIMIT = 16384
need = signal.need


def load(path):
    """Read one stable regular file in a seller-controlled directory."""
    need(path.resolve(strict=True) == path)
    info = path.lstat()
    need(
        stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= LIMIT
    )
    stamp = origin.signature(info)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        need(origin.signature(os.fstat(fd)) == stamp)
        with os.fdopen(fd, "rb", closefd=False) as stream:
            raw = stream.read(info.st_size + 1)
        need(len(raw) == info.st_size)
        need(origin.signature(os.fstat(fd)) == origin.signature(path.lstat()) == stamp)
    finally:
        os.close(fd)
    try:
        hint = origin.board.read(raw)
    except RecursionError:
        raise ValueError("Invalid snapshot") from None
    signal.validate(hint)
    need(hint["sku"] == "INBOX-0")
    return hint, stamp


class Session(origin.Session):
    def __init__(self, path):
        path = Path(path)
        need(path.is_absolute() and ".." not in path.parts)
        self.at = self.confirmed = 0
        super().__init__(path)

    def read(self):
        hint, stamp = load(self.path)
        seq, confirmed = hint["now"][:2]
        text = origin.board.encode(hint).decode("ascii")
        # The subscription watermark is the seller's sequence. Two different
        # confirmations can have identical wall-clock timestamps.
        need(confirmed >= self.confirmed)
        need(seq > self.at or (seq == self.at and text == self.text))
        self.at, self.confirmed, self.text, self.stamp = seq, confirmed, text, stamp
        self.rejected = None
        return text


def main():
    try:
        need(
            len(sys.argv) == 2
            and hasattr(os, "O_NOFOLLOW")
            and hasattr(os, "O_NONBLOCK")
        )
        origin.serve(Session(sys.argv[1]), sys.stdin.buffer, sys.stdout.buffer)
    except origin.ERRORS:
        print("hold", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
