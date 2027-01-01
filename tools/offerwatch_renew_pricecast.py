"""One public KRW group on a trusted, ordered SSE connection."""

import base64
import json
import re
import runpy
import zlib
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_freshgroup as fg
else:
    fg = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("group.py"))))

need = fg.require
LIMIT = 32768
WIRE = re.compile(rb"id:([1-9][0-9]{0,14})\ndata:([!-~]+)\n\n")
PING = b":keep\n\n"


def check_word(previous, quote):
    """Detect accidental base or value mismatches. The host authenticates the stream."""
    return zlib.crc32(
        fg.raw(
            [
                quote.market.identity(),
                quote.market.codes,
                previous.revision,
                previous.at,
                previous.totals,
                quote.revision,
                quote.at,
                quote.totals,
            ]
        )
    )


def varint(n):
    need(type(n) is int and 0 <= n <= 253402300799999)
    data = bytearray()
    while n >= 128:
        data.append(128 | (n & 127))
        n >>= 7
    data.append(n)
    return data


def take(buf, offset):
    n = 0
    for i in range(7):
        need(offset < len(buf))
        b = buf[offset]
        offset += 1
        n |= (b & 127) << (7 * i)
        if b < 128:
            need((not i or b) and n <= 253402300799999)
            return n, offset
    raise ValueError("overlong number")


def diff_body(previous, quote, pairs, crc):
    raw = varint(quote.at - previous.at)
    for i, v in pairs:
        raw.append(i)
        if v is None:
            raw.append(0)
        else:
            delta = v - (previous.totals[i] or 0)
            raw.extend(varint(2 * delta + 1 if delta >= 0 else -2 * delta))
    raw.extend(crc.to_bytes(4, "big"))
    return b"d" + base64.b64encode(raw)


def binary(data, previous):
    need(len(data) >= 5)
    crc = int.from_bytes(data[-4:], "big")
    buf = data[:-4]
    dt, offset = take(buf, 0)
    pairs = []
    while offset < len(buf):
        i = buf[offset]
        need(i < len(previous.totals))
        n, offset = take(buf, offset + 1)
        value = None
        if n:
            delta = n // 2 if n % 2 else -(n // 2)
            value = (previous.totals[i] or 0) + delta
        pairs.append([i, value])
    return dt, crc, pairs


def event(quote, previous=None, *, mode="compact"):
    """Produce one complete data event. Start every new connection with a full snapshot."""
    need(type(quote) is fg.Quote and mode in ("compact", "json", "full"))
    prefix = b"id:" + str(quote.revision).encode("ascii") + b"\ndata:"
    if previous is None:
        data = b"s" + base64.b64encode(fg.payload(quote))
    else:
        need(type(previous) is fg.Quote and quote.market == previous.market)
        need(quote.revision == previous.revision + 1 and quote.at > previous.at)
        data = b"f" + base64.b64encode(fg.payload(quote, previous, compact=False))
        if mode != "full":
            pairs = [
                [i, v] for i, v in enumerate(quote.totals) if previous.totals[i] != v
            ]
            crc = check_word(previous, quote)
            data = min(data, fg.raw([quote.at - previous.at, crc, pairs]), key=len)
            if mode == "compact":
                data = min(data, diff_body(previous, quote, pairs, crc), key=len)
    return prefix + data + b"\n\n"


def unbase(data):
    b = base64.b64decode(data, validate=True)
    need(base64.b64encode(b) == data)
    return b


def receive(market, frame, previous=None, *, now=None):
    """Reject gaps, repeats and expired frames. Reconnect with no prior on failure."""
    need(type(market) is fg.Market and type(frame) is bytes and len(frame) <= LIMIT)
    match = WIRE.fullmatch(frame)
    need(match)
    serial = fg.number(int(match[1]))
    data = match[2]
    if previous is not None:
        need(
            type(previous) is fg.Quote
            and previous.market == market
            and serial == previous.revision + 1
        )
    if data[:1] in (b"s", b"f"):
        need((previous is None) == data.startswith(b"s"))
        q = fg.receive(market, unbase(data[1:]), previous, now=now)
        need(q.revision == serial and (previous is None or q.at > previous.at))
        return q
    need(previous is not None)
    if data.startswith(b"d"):
        dt, crc, pairs = binary(unbase(data[1:]), previous)
    else:
        try:
            body = json.loads(data)
            need(type(body) is list and len(body) == 3 and fg.raw(body) == data)
        except (RecursionError, OverflowError):
            raise ValueError("bad JSON") from None
        dt, crc, pairs = body
    at = previous.at + fg.number(dt)
    totals = list(previous.totals)
    need(type(pairs) is list and len(pairs) <= len(totals))
    last = -1
    for row in pairs:
        need(type(row) is list and len(row) == 2)
        i, v = row
        need(type(i) is int and last < i < len(totals) and totals[i] != v)
        totals[i] = v
        last = i
    q = fg.Quote(market, serial, at, tuple(totals))
    need(type(crc) is int and check_word(previous, q) == crc)
    need(q.fresh(fg.clock() if now is None else now))
    return q
