"""Fixed schedule for replay of public totals with a controlled failure."""

import itertools
import json
from hashlib import sha256
from pathlib import Path

from tools.offerwatch_renew_pricecast_stream import MODES, fg, fields

ROOT = Path(__file__).resolve().parents[1]
RAW = "results/measured/catch-renew-pricecast-workers-first.json"
SOURCE = "e72c882bb3b41c9265f7b7596c377e030d79761edf611519c1312d1bff051c4a"
CASES = ("sparse", "dense", "reset")
ARMS = ("poll", *MODES)
STEP = 60
MS = 1000000
SIZE = 32


def read():
    b = (ROOT / RAW).read_bytes()
    fg.require(sha256(b).hexdigest() == SOURCE)
    waves = json.loads(b)["shop"]["trials"][0]["waves"]
    a, b = [w["events"][0]["result"]["rows"] for w in waves]
    fg.require(list(a) == list(b) and len(a) == 64)
    return tuple(a), tuple(
        tuple(
            u + s + f if stock > held else None for u, s, f, stock, held in v.values()
        )
        for v in (b, a)
    )


def editions(data, case, start):
    codes, prices = data
    fg.require(case in CASES and start % MS == 0)
    market = fg.Market("shop", "04524", "G1", codes, start // MS + SIZE * STEP)
    seq = []
    for i in range(SIZE):
        amounts = prices[i % 2]
        if case == "dense":
            amounts = tuple(
                v
                if k in ("OW-C", "OW-F")
                else v + 1 + ((i + 1) * (j + 101) * 379) % 47801
                for j, (k, v) in enumerate(zip(codes, amounts, strict=True))
            )
        seq.append(fg.Quote(market, i + 1, start // MS + i * STEP, amounts))
    return seq


def spans(case):
    points = (0, 9, 17, 25, SIZE) if case == "reset" else (0, SIZE)
    return list(itertools.pairwise(points))


def head(arm, n):
    if arm == "poll":
        fields_ = f"Content-Type: application/json\r\nContent-Encoding: gzip\r\nCache-Control: no-store\r\nContent-Length: {n}\r\n".encode()
    else:
        fields_ = fields(arm)
    return b"HTTP/1.1 200 OK\r\n" + fields_ + b"Connection: close\r\n\r\n"


def request(arm, i, port):
    fg.require(arm in ARMS and 0 <= i < SIZE)
    return f"GET /{arm}/{i + 1} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nAccept-Encoding: gzip\r\nConnection: close\r\n\r\n".encode()
