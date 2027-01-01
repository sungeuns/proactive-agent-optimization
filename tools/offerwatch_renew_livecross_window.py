"""Seller archive and local decoder. Use only with a trusted publisher and transport."""

import base64
import json
import runpy
import sys
import zlib
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_pricecast as cast
else:
    cast = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("cast.py"))))
fg = cast.fg
need = fg.require
VERSION = "OfferWatch-Window-1"
MAX_INPUT = 110000
MAX_ROWS = 129
MAX_AGE = 86400000


def market(m):
    need(
        type(m) is dict
        and set(m) == {"shop", "zone", "block", "codes", "until"}
        and type(m["codes"]) is list
    )
    return fg.Market(m["shop"], m["zone"], m["block"], tuple(m["codes"]), m["until"])


def prices(scope, rows, now):
    need(type(rows) is list and 2 <= len(rows) <= MAX_ROWS)
    prev = None
    for row in rows:
        need(type(row) is list and len(row) == 3 and type(row[2]) is list)
        quote = fg.Quote(scope, row[0], row[1], tuple(row[2]))
        if prev:
            need(quote.revision == prev.revision + 1 and quote.at > prev.at)
        prev = quote
    need(prev.fresh(now) and now - rows[0][1] <= MAX_AGE)


def seal(m, rows, *, now=None):
    """Encode an inclusive baseline and subsequent consecutive seller releases."""
    scope = market(m)
    prices(scope, rows, fg.clock() if now is None else now)
    body = [VERSION, scope.identity(), scope.codes, rows]
    need(len(fg.raw(body)) <= MAX_INPUT)
    packet = fg.pack(body)
    need(len(packet) <= 65536)
    return packet


def restore(m, prior, packet, *, now=None):
    """A previous quote is only a continuity anchor. Only the tip may be displayed."""
    scope = market(m)
    need(type(packet) is bytes and 0 < len(packet) <= 65536)
    try:
        d = zlib.decompressobj(31)
        raw = d.decompress(packet, MAX_INPUT + 1)
        need(d.eof and not d.unused_data and len(raw) <= MAX_INPUT)
        data = json.loads(raw.decode("ascii"))
        need(type(data) is list and len(data) == 4)
        rows = data[-1]
        need(raw == fg.raw([VERSION, scope.identity(), scope.codes, rows]))
        prices(scope, rows, fg.clock() if now is None else now)
        need(fg.raw(rows[0]) == fg.raw(prior))
        return rows[1:]
    except (RecursionError, zlib.error, OverflowError):
        raise ValueError("invalid archive") from None


def decode(api, data):
    m, mode, prior, floor, encoded = data
    packet = base64.b64decode(encoded, validate=True)
    if mode == "window":
        return restore(m, prior, packet)
    need(mode == "stream")
    scope = market(m)
    prev = fg.Quote(scope, prior[0], prior[1], tuple(prior[2])) if prior else None
    parts = packet.split(b"\n\n")
    need(len(packet) < 98304 and parts[-1] == b"" and len(parts) <= 129)
    rows = []
    for part in parts[:-1]:
        frame = part + b"\n\n"
        if frame == cast.PING:
            continue
        q = cast.receive(scope, frame, prev)
        row = [q.revision, q.at, list(q.totals)]
        if prev is None and floor:
            need(row == floor or (row[0] > floor[0] and row[1] > floor[1]))
        rows.append(row)
        prev = q
    return rows


def unique(parts):
    d = dict(parts)
    need(len(d) == len(parts))
    return d


def serve(source, sink):
    for line in iter(lambda: source.readline(MAX_INPUT + 1), b""):
        need(len(line) <= MAX_INPUT and line.endswith(b"\n"))
        body = json.loads(line.decode("ascii"), object_pairs_hook=unique)
        need(type(body) is dict and set(body) == {"market", "rows"})
        packet = seal(body["market"], body["rows"])
        sink.write(base64.b64encode(packet) + b"\n")
        sink.flush()


if __name__ == "__main__":
    try:
        need(len(sys.argv) == 1)
        serve(sys.stdin.buffer, sys.stdout.buffer)
    except (ValueError, TypeError, OSError, KeyError, RecursionError, OverflowError):
        sys.exit("Cannot publish this window. Supply a fresh baseline.")
