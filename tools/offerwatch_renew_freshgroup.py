"""A single public group of delivered KRW totals. No per-customer inputs or I/O."""

import contextvars
import gzip
import json
import re
import time
import zlib
from concurrent.futures import Future
from dataclasses import dataclass
from hashlib import sha256
from threading import Lock

LIMIT = 16384
LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def require(ok):
    if not ok:
        raise ValueError("unusable public quote")


def number(value):
    require(type(value) is int and 0 < value <= 253402300799999)
    return value


def label(value):
    require(type(value) is str and LABEL.fullmatch(value))
    return value


def clock():
    return time.time_ns() // 1000000


@dataclass(frozen=True)
class Market:
    shop: str
    zone: str
    block: str
    codes: tuple[str, ...]
    until: int

    def __post_init__(self):
        label(self.shop)
        label(self.zone)
        label(self.block)
        number(self.until)
        require(type(self.codes) is tuple and 1 <= len(self.codes) <= 64)
        require(len({label(k).lower() for k in self.codes}) == len(self.codes))

    def identity(self):
        return [self.shop, self.zone, self.block, self.until]


@dataclass(frozen=True)
class Quote:
    market: Market
    revision: int
    at: int
    totals: tuple[int | None, ...]

    def __post_init__(self):
        require(type(self.market) is Market)
        number(self.revision)
        require(number(self.at) < self.market.until)
        require(
            type(self.totals) is tuple and len(self.totals) == len(self.market.codes)
        )
        for v in self.totals:
            require(v is None or number(v) <= 3000000000)

    def fresh(self, now):
        return self.at <= number(now) < min(self.market.until, self.at + 3000)

    def tag(self):
        # Consistency check for local reconstruction. No authentication.
        return sha256(
            raw([self.market.identity(), self.market.codes, self.revision, self.totals])
        ).hexdigest()


def raw(x):
    return json.dumps(x, separators=(",", ":"), allow_nan=False).encode("ascii")


def pack(x):
    return gzip.compress(raw(x), compresslevel=6, mtime=0)


def payload(quote, previous=None, *, compact=True):
    """Transmit the least compressed bytes for this device's public baseline."""
    require(type(quote) is Quote and type(compact) is bool)
    market = quote.market
    prefix = [market.identity(), quote.revision, quote.at]
    if previous is None:
        return pack([*prefix, "start", market.codes, quote.totals])
    require(type(previous) is Quote and previous.market == market)
    require(quote.revision >= previous.revision and quote.at >= previous.at)
    require(quote.revision != previous.revision or quote.totals == previous.totals)
    full = pack([*prefix, "all", quote.totals])
    if not compact:
        return full
    edits = [[i, v] for i, v in enumerate(quote.totals) if previous.totals[i] != v]
    change = pack([*prefix, "edit", previous.revision, edits, quote.tag()])
    return change if len(change) < len(full) else full


def unpack(blob):
    require(type(blob) is bytes and 0 < len(blob) <= LIMIT)
    try:
        d = zlib.decompressobj(31)
        content = d.decompress(blob, LIMIT + 1)
        require(d.eof and len(content) <= LIMIT and not d.unused_data)
        data = json.loads(content.decode("ascii"))
        require(type(data) is list)
        return data
    except (UnicodeError, zlib.error, RecursionError):
        raise ValueError("invalid public response") from None


def receive(market, blob, previous=None, *, now=None):
    """Return a newly checked quote. A rejected frame never replaces the prior one."""
    require(type(market) is Market)
    data = unpack(blob)
    require(len(data) >= 5 and raw(data[0]) == raw(market.identity()))
    rev, at, kind = number(data[1]), number(data[2]), data[3]
    if previous is None:
        require(len(data) == 6 and kind == "start" and data[4] == list(market.codes))
        totals = data[5]
    else:
        require(type(previous) is Quote and previous.market == market)
        require(rev >= previous.revision and at >= previous.at)
        if kind == "all":
            require(len(data) == 5)
            totals = data[4]
        else:
            require(
                kind == "edit"
                and len(data) == 7
                and number(data[4]) == previous.revision
            )
            totals = list(previous.totals)
            require(type(data[5]) is list and len(data[5]) <= len(totals))
            last = -1
            for pair in data[5]:
                require(type(pair) is list and len(pair) == 2)
                i, v = pair
                require(type(i) is int and last < i < len(totals) and v != totals[i])
                totals[i] = v
                last = i
    require(type(totals) is list)
    quote = Quote(market, rev, at, tuple(totals))
    require(quote.fresh(clock() if now is None else now))
    if previous is not None and previous.revision == rev:
        require(previous.totals == quote.totals)
    if kind == "edit":
        require(quote.tag() == data[6])
    return quote


class Group:
    """One instance per immutable public scope. Never attach private state.

    The host supplies a trusted public source with its own I/O timeout. The
    generation is local and advances on explicit invalidation. Completed
    requests are never cached here. Each caller checks its own deadline.
    """

    def __init__(self, market, source, *, by_revision=False, now=clock):
        require(type(market) is Market and callable(source) and callable(now))
        require(type(by_revision) is bool)
        self.market = market
        self._read = source
        self._now = now
        self._by_revision = by_revision
        self._guard = Lock()
        self._generation = 0
        self._pending = {}

    def invalidate(self):
        with self._guard:
            self._generation += 1

    def current(self, generation, quote):
        with self._guard:
            return (
                type(generation) is int
                and generation == self._generation
                and type(quote) is Quote
                and quote.market == self.market
                and quote.fresh(self._now())
            )

    def fetch(self, previous=None, *, deadline=None):
        require(
            previous is None
            or (type(previous) is Quote and previous.market == self.market)
        )
        until = (
            self.market.until
            if deadline is None
            else min(number(deadline), self.market.until)
        )
        require(number(self._now()) < until)
        partition = previous.revision if self._by_revision and previous else 0
        with self._guard:
            generation = self._generation
            key = (generation, partition)
            owner = key not in self._pending
            if owner:
                self._pending[key] = Future()
            task = self._pending[key]
        if owner:
            try:
                quote = contextvars.Context().run(self._read, self.market)
                require(self.current(generation, quote))
            except BaseException as exc:
                with self._guard:
                    del self._pending[key]
                task.set_exception(exc)
                raise
            with self._guard:
                del self._pending[key]
            task.set_result(quote)
        else:
            quote = task.result(timeout=max(0, (until - self._now()) / 1000))
        require(self.current(generation, quote) and self._now() < until)
        return generation, quote
