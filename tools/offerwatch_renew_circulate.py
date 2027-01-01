"""One trusted local sender, fixed 16-item catalog. No I/O or shared carts."""

import hashlib
import json
import struct
import zlib

from . import offerwatch_renew_shortlist as s

need = s.need
HEADER = struct.Struct("!2s16sQ")
MAX_AGE = 2000


def binding(round_id, end, rows, shop="woo-lab"):
    s.states(round_id)
    need(type(end) is int and 0 < end < 2**53)
    need(type(shop) is str and shop.isascii() and 0 < len(shop) <= 128)
    need(type(rows) is list and len(rows) == 16)
    s.order(rows, 65535, 100000)
    for row, key in zip(rows, s.KEYS, strict=True):
        need(row[1] == key)
    data = [shop, "simple/KRW/KR/63122/1/4000", round_id, end, rows]
    return hashlib.sha256(s.w.pack(data).encode()).digest()[:16]


def flags(rows):
    need(type(rows) is list and len(rows) == 16)
    found = {}
    for r in rows:
        need(type(r) is dict and set(r) == {"sku", "extensions"})
        k = r["sku"]
        need(type(k) is str and k in s.KEYS and k not in found)
        ext = r["extensions"]
        need(type(ext) is dict and set(ext) == {"ow_lab"})
        unit = ext["ow_lab"]
        need(type(unit) is dict and set(unit) == {"can_add_one"})
        bit = unit["can_add_one"]
        need(type(bit) is bool)
        found[k] = bit
    return sum(1 << i for i, k in enumerate(s.KEYS) if found[k])


def unique(pairs):
    need(len(dict(pairs)) == len(pairs))
    return dict(pairs)


def inflate(body):
    need(type(body) is bytes and 0 < len(body) <= 4096)
    stream = zlib.decompressobj(wbits=31)
    try:
        raw = stream.decompress(body, 8193)
        need(stream.eof and not stream.unused_data and len(raw) <= 8192)
        return flags(json.loads(raw.decode("ascii"), object_pairs_hook=unique))
    except (zlib.error, RecursionError, UnicodeError) as exc:
        raise ValueError("bad feed") from exc


def message(tag, before, body, mode):
    need(mode in ("bits", "gzip") and type(tag) is bytes and len(tag) == 16)
    need(type(before) is int and 0 < before < 2**53)
    mask = inflate(body)
    return HEADER.pack(b"B1" if mode == "bits" else b"G1", tag, before) + (
        mask.to_bytes(2, "big") if mode == "bits" else body
    )


def choose(frame, tag, last, now, end, candidates):
    """Tag checks alignment, not authorship. Each listener owns its high-water mark."""
    need(type(frame) is bytes and HEADER.size < len(frame) <= HEADER.size + 4096)
    need(type(tag) is bytes and len(tag) == 16)
    name, scope, sent = HEADER.unpack_from(frame)
    need(scope == tag and name in (b"B1", b"G1"))
    need(all(type(n) is int and 0 <= n < 2**53 for n in (last, now, end)))
    need(last < sent <= now < end and now - sent <= MAX_AGE)
    body = frame[HEADER.size :]
    if name == b"B1":
        need(len(body) == 2)
        mask = int.from_bytes(body, "big")
    else:
        mask = inflate(body)
    need(
        type(candidates) is list
        and all(type(k) is str and k in s.KEYS for k in candidates)
    )
    need(len(set(candidates)) == len(candidates))
    return sent, [k for k in candidates if mask & (1 << s.KEYS.index(k))][:1]
