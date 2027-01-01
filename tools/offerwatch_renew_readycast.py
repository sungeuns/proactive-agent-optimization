"""One fixed role per stdio child. Never reuse an account across file pairs."""

import base64
import json
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace


def need(condition):
    if not condition:
        raise ValueError("invalid local request")


def api(filename):
    return SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name(filename))))


def unique(pairs):
    d = dict(pairs)
    need(len(d) == len(pairs))
    return d


def decode(cast, data):
    m, mode, prior, floor, encoded = data
    fg = cast.fg
    need(mode in ("stream", "full"))
    market = fg.Market(m["shop"], m["zone"], m["block"], tuple(m["codes"]), m["until"])
    prev = fg.Quote(market, prior[0], prior[1], tuple(prior[2])) if prior else None
    packet = base64.b64decode(encoded, validate=True)
    parts = packet.split(b"\n\n")
    need(len(packet) < 98304 and parts[-1] == b"" and len(parts) <= 129)
    count = 0
    for part in parts[:-1]:
        frame = part + b"\n\n"
        if frame == cast.PING:
            continue
        quote = cast.receive(market, frame, prev if mode == "stream" else None)
        if prev:
            need(quote.revision == prev.revision + 1 and quote.at > prev.at)
        elif floor:
            same = (
                quote.revision == floor[0]
                and quote.at == floor[1]
                and list(quote.totals) == floor[2]
            )
            need(same or (quote.revision > floor[0] and quote.at > floor[1]))
        prev = quote
        count += 1
    return [count, [prev.revision, prev.at, prev.totals] if count else None]


def serve(args, source, sink):
    if args == ["reader"]:
        cast = api("cast.py")
        maximum = 160000

        def handle(body):
            return decode(cast, body)
    else:
        role, path, db = args
        need(
            role == "account"
            and path != db
            and all(Path(k).is_absolute() for k in [path, db])
        )
        dispatch = api("dispatch.py")
        maximum = 4096

        def handle(body):
            return dispatch.request(Path(db), Path(path), body)

    print('0 "ready"', file=sink, flush=True)
    sequence = 0
    while line := source.readline(maximum + 24):
        sequence += 1
        ident, raw = line.split(b" ", 1)
        need(
            ident == str(sequence).encode()
            and raw.endswith(b"\n")
            and len(raw) <= maximum
        )
        try:
            body = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
            answer = handle(body)
        except (
            ValueError,
            TypeError,
            OverflowError,
            KeyError,
            IndexError,
            RecursionError,
        ):
            answer = None
        print(
            sequence,
            json.dumps(answer, separators=(",", ":"), allow_nan=False),
            file=sink,
            flush=True,
        )


if __name__ == "__main__":
    try:
        serve(sys.argv[1:], sys.stdin.buffer, sys.stdout)
    except (ValueError, OSError, TypeError, RecursionError):
        sys.exit(2)
