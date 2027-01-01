"""Produce complete SSE frames from trusted, non-personalized KRW quote pairs."""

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


def unique(pairs):
    d = dict(pairs)
    fg.require(len(d) == len(pairs))
    return d


def encode(raw):
    fg.require(0 < len(raw) <= 32768)
    r = json.loads(raw.decode("ascii"), object_pairs_hook=unique)
    fg.require(
        type(r) is dict
        and set(r) == {"shop", "zone", "block", "until", "codes", "current", "previous"}
        and type(r["codes"]) is list
    )
    m = fg.Market(r["shop"], r["zone"], r["block"], tuple(r["codes"]), r["until"])

    def quote(item):
        fg.require(type(item) is list and len(item) == 3 and type(item[2]) is list)
        return fg.Quote(m, item[0], item[1], tuple(item[2]))

    current = quote(r["current"])
    previous = None if r["previous"] is None else quote(r["previous"])
    packet = cast.event(current, previous)
    fg.require(current.fresh(fg.clock()))
    return packet


def serve(source, output):
    while raw := source.readline(32769):
        output.write(encode(raw))
        output.flush()


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--ready"]:
            sys.stdout.buffer.write(cast.PING)
            sys.stdout.buffer.flush()
        else:
            fg.require(len(sys.argv) == 1)
        serve(sys.stdin.buffer, sys.stdout.buffer)
    except (ValueError, OSError, KeyError, OverflowError, TypeError, RecursionError):
        sys.exit("Public snapshot required. Reopen with a fresh full release.")
