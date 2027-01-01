"""Public numbered pages of catalog changes. For a trusted, fixed roster and source."""

import json
import re
from hashlib import sha256

from .offerwatch_renew_firstagain import label, need, number, unique

WIDTH = 100


def encode(doc):
    return json.dumps(doc, separators=(",", ":"), allow_nan=False).encode("ascii")


def validate(shop, n, tick, kind, rows):
    label(shop)
    number(n, 100001)
    number(tick, 100000001, 0)
    need(kind in ("full", "delta") and type(rows) is list and len(rows) <= 100000)
    if kind == "full":
        need(len(rows) == n)
    previous = -1
    for i, row in enumerate(rows, 1):
        need(type(row) is list and len(row) == 3)
        t, k, v = row
        number(k, n + 1)
        number(t, 300 * tick + 1, 0)
        if v is not None:
            number(v, 10**10)
        if kind == "full":
            need(k == i)
        else:
            need(tick > 0 and t > (tick - 1) * 300 and t >= previous)
        previous = t


def pages(shop, n, tick, kind, rows):
    validate(shop, n, tick, kind, rows)
    prefix = [shop, n, tick, kind, len(rows)]
    digest = sha256(encode([*prefix, rows])).hexdigest()
    return [
        encode([*prefix, digest, i // WIDTH, rows[i : i + WIDTH]])
        for i in range(0, max(1, len(rows)), WIDTH)
    ]


def read(shop, n, tick, kind, fetch):
    """Reject a partial or mixed publication before the reader can update its cursor."""
    received = []
    total = 1
    index = 0
    digest = None
    while index == 0 or len(received) < total:
        raw = fetch(tick, kind, index)
        need(type(raw) is bytes and len(raw) <= 8192)
        data = json.loads(raw.decode("ascii"), object_pairs_hook=unique)
        need(type(data) is list and len(data) == 8)
        name, count, seq, mode, size, token, part, rows = data
        need(
            name == shop
            and number(count, 100001) == n
            and number(seq, 100000001, 0) == tick
            and mode == kind
        )
        need(
            number(part, 1001, 0) == index
            and type(token) is str
            and re.fullmatch("[a-f0-9]{64}", token)
        )
        number(size, 100001, 0)
        if digest is None:
            total, digest = size, token
        need(
            total == size
            and digest == token
            and type(rows) is list
            and len(rows) == min(WIDTH, total - index * WIDTH)
        )
        received.extend(rows)
        index += 1
    validate(shop, n, tick, kind, received)
    need(sha256(encode([shop, n, tick, kind, total, received])).hexdigest() == digest)
    return received


class Mirror:
    """Commit each complete edition in order. Full replacement loses intermediate events."""

    def __init__(self, shop, n):
        self.shop = label(shop)
        self.n = number(n, 100001)
        self.tick = -1
        self.latest = {}

    def sync(self, tick, kind, fetch):
        number(tick, 100000001, 0)
        need(
            tick > self.tick
            and (kind == "full" or (self.tick >= 0 and tick == self.tick + 1))
        )
        rows = read(self.shop, self.n, tick, kind, fetch)
        if kind == "full":
            for at, slot, value in rows:
                if slot in self.latest:
                    prior = self.latest[slot]
                    need(prior[0] < at or prior == (at, value))
            self.latest = {}
        for at, slot, value in rows:
            self.latest[slot] = (at, value)
        self.tick = tick
        return rows
