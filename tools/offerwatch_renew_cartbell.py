"""Ordered public quotes from a single trusted seller, plus an optional withdrawal."""

import json
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_pricecast as cast
else:
    cast = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("cast.py"))))

fg = cast.fg
need = fg.require


class Publisher:
    """One trusted, serialized writer, one pipe. Abort this session on any error."""

    def __init__(self, shop, zone, block, codes, until):
        need(type(codes) is list)
        self.market = fg.Market(shop, zone, block, tuple(codes), until)
        self.last = None
        self.paused = False
        self.failed = False

    def issue(self, revision, at, action, data, *, now=None):
        need(not self.failed)
        self.failed = True
        need(type(data) is list)
        need(revision == (self.last.revision + 1 if self.last else 1))
        if action == "check":
            totals = data
        else:
            need(action == "withdraw" and self.last and not self.paused)
            # A partial pause must not extend the validity of unrelated old prices.
            # Each independent product/region group has its own publication channel.
            need(not data)
            totals = [None] * len(self.market.codes)
        quote = fg.Quote(self.market, revision, at, tuple(totals))
        need(quote.fresh(fg.clock() if now is None else fg.number(now)))
        packet = cast.event(quote, self.last)
        self.last = quote
        self.paused = action == "withdraw"
        self.failed = False
        return packet


def serve(source, output):
    def read():
        raw = source.readline(8193)
        if not raw:
            return None
        need(len(raw) <= 8192 and raw.endswith(b"\n"))
        row = json.loads(raw.decode("ascii"))
        need(type(row) is list)
        return row

    config = read()
    need(config and len(config) == 5)
    writer = Publisher(*config)
    while (row := read()) is not None:
        need(len(row) == 4)
        output.write(writer.issue(*row))
        output.flush()
    need(writer.last is not None)


if __name__ == "__main__":
    try:
        need(len(sys.argv) == 1)
        serve(sys.stdin.buffer, sys.stdout.buffer)
    except (ValueError, OSError, TypeError, OverflowError, RecursionError):
        sys.exit("Reopen with a new verified price.")
