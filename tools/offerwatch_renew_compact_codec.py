"""An SSE profile for public, bounded, active-only Bulletin snapshots."""

import io
import json

from . import offerwatch_renew_bulletin as api
from .offerwatch_renew_watchlist import integer, require

MAX_SEQ = 2147483647
PATH = "/offerwatch/compact"


def dump(value):
    return json.dumps(value, allow_nan=False, separators=(",", ":")).encode("ascii")


def full(seq, page):
    """Encode a trusted Bulletin Page after the normal source validation."""
    integer(seq, 1, MAX_SEQ)
    require(not page.more)
    return (
        b"data: "
        + dump([1, seq, page.at, page.next, list(page.items.values())])
        + b"\n\n"
    )


def delta(seq, page, base, previous):
    integer(seq, 2, MAX_SEQ)
    integer(base, 1, seq - 1)
    require(not page.more and not previous.more and previous.at <= page.at)
    removed = [i for i in previous.items if i not in page.items]
    edits = [r for i, r in page.items.items() if r != previous.items.get(i)]
    return (
        b"data: " + dump([2, seq, page.at, page.next, base, removed, edits]) + b"\n\n"
    )


def parse_rows(at, nxt, rows):
    require(type(rows) is list and len(rows) <= 1000)
    return api.parse(
        dump({"v": 1, "at": at, "items": rows, "next": nxt, "more": False}),
        api.BULLETIN,
    )


class Decoder:
    """One per HTTPS response. On any gap, abandon the connection and its cache."""

    def __init__(self):
        self.page = None
        self.seq = 0
        self.at = 0
        self.failed = False

    def data(self, raw):
        require(len(raw) <= api.MAX_BYTES)
        obj = json.loads(raw.decode("ascii"))
        require(type(obj) is list and len(obj) in (5, 7) and dump(obj) == raw)
        tag, seq, at, nxt = obj[:4]
        integer(tag, 1, 2)
        integer(seq, self.seq + 1, MAX_SEQ)
        integer(at, max(1, self.at), api.wire.EPOCH)
        if tag == 1:
            require(len(obj) == 5)
            page = parse_rows(at, nxt, obj[4])
        else:
            require(len(obj) == 7 and self.page is not None)
            base, removed, edits = obj[4:]
            integer(base, self.seq, self.seq)
            require(type(removed) is list and len(removed) <= 1000)
            rows = self.page.items.copy()
            last = 0
            for key in removed:
                last = integer(key, last + 1, MAX_SEQ)
                require(key in rows)
                del rows[key]
            changes = parse_rows(at, nxt, edits)
            require(not changes.items.keys() & set(removed))
            rows.update(changes.items)
            require(
                len(rows) <= 1000
                and len({r.sku.lower() for r in rows.values()}) == len(rows)
            )
            # Unchanged items still need to be active under the new seller clock.
            require(all(r.end > at for r in rows.values()))
            page = api.Page(at, dict(sorted(rows.items())), nxt, False)
        self.page, self.seq, self.at = page, seq, at
        # Never allow a caller to mutate the baseline of a subsequent change.
        return page._replace(items=page.items.copy())

    def read(self, stream):
        require(not self.failed)
        self.failed = True
        line = stream.readline(api.MAX_BYTES + 8)
        if not line:
            raise ConnectionError("stream ended")
        if line == b": keepalive\n":
            require(stream.readline(2) == b"\n")
            result = "beat"
        elif line == b"event: hold\n":
            require(
                stream.readline(10) == b"data: {}\n" and stream.readline(2) == b"\n"
            )
            self.page = None
            result = "hold"
        else:
            require(
                line.startswith(b"data: ")
                and line.endswith(b"\n")
                and stream.readline(2) == b"\n"
            )
            result = self.data(line[6:-1])
        self.failed = False
        return result

    def packet(self, blob):
        require(type(blob) is bytes)
        stream = io.BytesIO(blob)
        result = self.read(stream)
        if stream.read(1):
            self.failed = True
            raise ValueError("exactly one packet required")
        return result
