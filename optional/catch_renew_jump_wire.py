"""Bounded public catalogue experiment, ordinal plates, no persistent user state."""

import ctypes
import gzip
import hashlib
import struct
from array import array
from dataclasses import dataclass
from functools import lru_cache


def check(ok):
    if not ok:
        raise ValueError("Invalid price recovery record")


EMPTY = (0, 0)
HEADER = struct.Struct(">2sBBBI16s16s")
CODECS = ("raw", "gzip", "br")
KINDS = ("current_full", "current_diff", "full", "replay", "jump_diff", "jump_dense")


@lru_cache(maxsize=1)
def libs():
    enc = ctypes.CDLL("libbrotlienc.so.1")
    dec = ctypes.CDLL("libbrotlidec.so.1")
    size = ctypes.c_size_t
    ptr = ctypes.c_char_p
    enc.BrotliEncoderMaxCompressedSize.argtypes = [size]
    enc.BrotliEncoderMaxCompressedSize.restype = size
    types = [size, ptr, ctypes.POINTER(size), ctypes.c_void_p]
    enc.BrotliEncoderCompress.argtypes = [ctypes.c_int] * 3 + types
    dec.BrotliDecoderDecompress.argtypes = types
    return enc, dec


def compressed(data):
    """Compress each body independently. Only return sizes after checking both decoders."""
    enc, dec = libs()
    n = ctypes.c_size_t(enc.BrotliEncoderMaxCompressedSize(len(data)))
    buf = ctypes.create_string_buffer(n.value)
    check(
        enc.BrotliEncoderCompress(5, 22, 0, len(data), data, ctypes.byref(n), buf) == 1
    )
    packed = buf.raw[: n.value]
    size = ctypes.c_size_t(len(data))
    out = ctypes.create_string_buffer(len(data))
    check(
        dec.BrotliDecoderDecompress(len(packed), packed, ctypes.byref(size), out) == 1
    )
    check(size.value == len(data) and out.raw == data)
    gz = gzip.compress(data, compresslevel=6, mtime=0)
    check(gzip.decompress(gz) == data)
    return [len(data), len(gz), len(packed)]


def tag(data):
    return hashlib.sha256(data).digest()[:16]


def put(out, n):
    check(0 <= n < 2**31)
    while n >= 128:
        out.append((n & 127) | 128)
        n >>= 7
    out.append(n)


def dense(values):
    out = bytearray()
    for v in values:
        put(out, 2 * v if v >= 0 else -2 * v - 1)
    return bytes(out)


def differences(old, new):
    out = bytearray()
    n = last = 0
    for i, (a, b) in enumerate(zip(old, new, strict=True), 1):
        if a != b:
            put(out, i - last)
            put(out, 2 * b if b >= 0 else -2 * b - 1)
            last = i
            n += 1
    put(out, 0)
    return bytes(out), n


def corrections(guessed, proof):
    out = bytearray()
    n = last = removed = 0
    for i, (a, b) in enumerate(zip(guessed, proof, strict=True), 1):
        if a != b:
            put(out, i - last)
            put(out, b[0])
            if b[0]:
                put(out, b[1])
            else:
                removed += 1
            last = i
            n += 1
    if n:
        put(out, 0)
    return bytes(out), n, removed


def infer(values, proof, base, latest):
    """Only a currently discounted item needs a separately stored prior normal price."""
    return tuple(
        EMPTY if now <= 0 or not old else (base, -old) if old < 0 else witness
        for old, witness, now in zip(values, proof, latest, strict=True)
    )


def fingerprint(salt, tick, prices, proof):
    vals = array("i", prices)
    if proof is not None:
        for i, (t, cents) in enumerate(proof):
            if t:
                vals.extend((i, t, cents))
    check(vals.itemsize == 4)
    # The experiment fixes the representation independent of machine byte order.
    if struct.pack("=I", 1)[0] == 1:
        vals.byteswap()
    return tag(salt + struct.pack(">BI", tick, len(prices)) + vals.tobytes())


@dataclass(frozen=True)
class State:
    tick: int
    values: tuple
    proof: tuple
    market: bytes

    def __post_init__(self):
        check(0 < self.tick < 256 and len(self.values) == len(self.proof) > 0)
        check(
            all(
                type(p) is int
                and -(2**30) <= p < 2**30
                and (
                    q == EMPTY or (p > 0 and 0 < q[0] < self.tick and 0 < q[1] < 2**30)
                )
                for p, q in zip(self.values, self.proof, strict=True)
            )
        )
        check(isinstance(self.market, bytes) and len(self.market) == 16)

    def stamp(self, historical):
        return fingerprint(
            self.market, self.tick, self.values, self.proof if historical else None
        )


def states(panels, keys, market):
    """Independent source of truth, keep only the last uninterrupted normal observation."""
    last = {}
    output = []
    for tick, rows in enumerate(panels, 1):
        prices = []
        proof = []
        for key in keys:
            price = rows.get(key, 0)
            if not price:
                last.pop(key, None)
            elif price < 0:
                last[key] = (tick, -price)
            prices.append(price)
            proof.append(last.get(key, EMPTY) if price > 0 else EMPTY)
        output.append(State(tick, tuple(prices), tuple(proof), market))
    return output


class Reader:
    def __init__(self, raw):
        self.raw = raw
        self.pos = 0

    def uint(self):
        n = 0
        for shift in range(0, 35, 7):
            check(self.pos < len(self.raw))
            byte = self.raw[self.pos]
            self.pos += 1
            n |= (byte & 127) << shift
            if byte < 128:
                check(n < 2**31 and (shift == 0 or byte != 0))
                return n
        raise ValueError("Unbounded field")

    def price(self):
        n = self.uint()
        return -(n // 2) - 1 if n & 1 else n // 2

    def changed(self, size):
        index = -1
        while gap := self.uint():
            index += gap
            check(index < size)
            yield index

    def prices(self, previous, full):
        if full:
            return tuple(self.price() for _ in previous)
        prices = list(previous)
        for i in self.changed(len(prices)):
            prices[i] = self.price()
        return tuple(prices)


def packet(kind, old, new, payload):
    code = KINDS.index(kind)
    historical = code >= 2
    full = kind in ("current_full", "full")
    return (
        HEADER.pack(
            b"J1",
            code,
            0 if full else old.tick,
            new.tick,
            len(new.values),
            bytes(16) if full else old.stamp(historical),
            new.stamp(historical),
        )
        + payload
    )


def restore(raw, old):
    """The prior confirmed catalogue supplies the public dictionary and market binding."""
    check(type(raw) is bytes and len(raw) >= HEADER.size)
    magic, kind, base, target, count, source, wanted = HEADER.unpack_from(raw)
    check(
        magic == b"J1"
        and kind < len(KINDS)
        and count == len(old.values)
        and base < target
    )
    historical = kind >= 2
    full = kind in (0, 2)
    if full:
        check(not base and source == bytes(16))
    else:
        check(base == old.tick and source == old.stamp(historical))
    stream = Reader(raw[HEADER.size :])
    if kind == 3:
        prices, proof = old.values, old.proof
        for step in range(base, target):
            flag = stream.uint()
            check(flag in (0, 1))
            latest = stream.prices(prices, flag)
            proof = infer(prices, proof, step, latest)
            prices = latest
    else:
        prices = stream.prices(old.values, full or kind == 5)
        proof = None
        if historical:
            proof = (
                [EMPTY] * count
                if full
                else list(infer(old.values, old.proof, base, prices))
            )
            if stream.pos < len(stream.raw):
                for i in stream.changed(count):
                    t = stream.uint()
                    proof[i] = (t, stream.uint()) if t else EMPTY
            proof = tuple(proof)
    check(stream.pos == len(stream.raw))
    if historical:
        State(target, prices, proof, old.market)
    check(fingerprint(old.market, target, prices, proof) == wanted)
    return prices, proof


def payloads(old, new, steps):
    predicted = infer(old.values, old.proof, old.tick, new.values)
    fix, edits, clears = corrections(predicted, new.proof)
    full = dense(new.values)
    standalone = corrections([EMPTY] * len(new.values), new.proof)[0]
    change, count = differences(old.values, new.values)
    if new.tick == old.tick + 1:
        check(not edits)
    body = [full, change, full + standalone, b"".join(steps), change + fix, full + fix]
    return body, [count, edits, clears, len(fix)]


def step(old, new):
    diff, _ = differences(old.values, new.values)
    full = dense(new.values)
    return b"\0" + diff if len(diff) <= len(full) else b"\1" + full
