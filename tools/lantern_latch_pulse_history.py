"""Offline Korean seller snapshots. Verification candidates only. No delivery."""

import re

from . import lantern_latch_pulse as p
from . import lantern_latch_pulse_local as local
from . import lantern_latch_pulse_pool as pool

need = p.need
VERSION = "kr-guest-history-1"
MAX_BASES = 32
FIELDS = "format series identity seq at policy slots parents terms prices history"
HASH = re.compile(r"[a-f0-9]{64}")


def _hash(value):
    need(type(value) is str and HASH.fullmatch(value))


def _load(raw):
    envelope = p.parse(raw)
    p.f.fields(envelope, "doc stamp")
    doc = envelope["doc"]
    p.f.fields(doc, FIELDS)
    need(envelope["stamp"] == p.digest(doc))
    need(doc["format"] == VERSION and doc["policy"] in ("fixed", "shared"))
    p.series_id(doc["series"])
    _hash(doc["identity"])
    prices = doc["prices"]
    p.totals(prices)
    terms = doc["terms"]
    need(type(terms) is dict and terms.keys() == prices.keys())
    at = doc["at"]
    need(type(at) is int and 0 < at <= p.f.now() and at % 1000 == 0)
    for sku, current in prices.items():
        row = terms[sku]
        need(type(row) is list and len(row) == 3)
        unit, fee, end = row
        p.f.positive(unit)
        need(type(fee) is int and fee >= 0 and unit + fee == current)
        need(
            end is None
            or (type(end) is int and at < end < 253402300800000 and end % 1000 == 0)
        )
    book = pool.Book.restore(
        doc["seq"],
        doc["slots"],
        doc["policy"],
        doc["history"],
        [prices[k] for k in sorted(prices)],
    )
    parents = doc["parents"]
    need(type(parents) is list and len(parents) <= MAX_BASES)
    last = book.seq
    for parent in parents:
        need(type(parent) is list and len(parent) == 2)
        number, stamp = parent
        need(type(number) is int and 0 < number < last)
        _hash(stamp)
        last = number
    return doc, book


def inspect(raw):
    """Validate a trusted local publication before reading its price table."""
    doc, _ = _load(raw)
    return doc


def publish(raws, *, series, slots=4, policy="shared", previous=None):
    """Each file is a new ordered observation, including repeated prices."""
    p.series_id(series)
    need(policy in ("fixed", "shared") and type(slots) is int and slots in pool.LIMITS)
    book = None
    last = 0
    parents = []
    if previous is not None:
        prior, book = _load(previous)
        need(
            (series, slots, policy)
            == (prior["series"], prior["slots"], prior["policy"])
        )
        keys = sorted(prior["prices"])
        identity = prior["identity"]
        last = prior["at"]
        parents = ([[book.seq, p.digest(prior)]] + prior["parents"])[:MAX_BASES]
    at = 0
    for raw in raws:
        at, prices, terms, stamp = local._read(raw)
        need(at > last)
        last = at
        if book is None:
            keys = sorted(prices)
            identity = stamp
            book = pool.Book(len(keys), slots, policy)
        need(identity == stamp and sorted(prices) == keys)
        book.push([prices[k] for k in keys])
    need(book is not None and at > 0)
    doc = {
        "format": VERSION,
        "series": series,
        "identity": identity,
        "seq": book.seq,
        "at": at,
        "policy": policy,
        "slots": slots,
        "parents": parents,
        "terms": terms,
        "prices": prices,
        "history": book.records(),
    }
    data = p.encode({"doc": doc, "stamp": p.digest(doc)})
    need(len(data) < p.LIMIT)
    return data


def review(first, latest, caps):
    """The agent supplies its own saved baseline and caps, never the seller."""
    p.totals(caps)
    saved = inspect(first)
    end, book = _load(latest)
    for key in ("identity", "series", "policy", "slots"):
        need(saved[key] == end[key])
    need(saved["at"] < end["at"] and saved["seq"] < book.seq)
    need([saved["seq"], p.digest(saved)] in end["parents"])
    need(caps.keys() <= end["prices"].keys() == saved["prices"].keys())
    pending = {}
    unknown = []
    current_only = []
    for i, sku in enumerate(sorted(end["prices"])):
        if sku not in caps:
            continue
        cap = caps[sku]
        now = end["prices"][sku]
        if saved["prices"][sku] > cap >= now:
            current_only.append(sku)
        result = book.query(i, cap, saved["seq"])
        if result == pool.UNKNOWN:
            unknown.append(sku)
        elif result is not None:
            pending[sku] = {"origin": result, "through": book.seq, "total": now}
        else:
            need(sku not in current_only)
    return {
        "through": book.seq,
        "pending": pending,
        "unknown": unknown,
        "current_only": current_only,
        "observed_at_ms": end["at"],
        "may_display": False,
        "sent": False,
    }


def plan(raws):
    """Count space required for *these* observations. No customer inputs."""
    tracks = {}
    seq = last = uniform = shared = 0
    for seq, raw in enumerate(raws, 1):
        at, prices, _, stamp = local._read(raw)
        need(at > last and seq <= 10000)
        last = at
        if not tracks:
            tracks = {sku: [] for sku in prices}
            identity = stamp
        need(stamp == identity and tracks.keys() == prices.keys())
        for sku, price in prices.items():
            row = tracks[sku]
            while row and row[-1] <= price:
                row.pop()
            row.append(price)
        sizes = [len(row) for row in tracks.values()]
        uniform = max(uniform, max(sizes) * len(prices))
        shared = max(shared, sum(sizes))
        need(shared <= 1000000)
    need(seq >= 2)
    n = len(tracks)
    return {
        "items": n,
        "observations": seq,
        "fixed_required": uniform,
        "shared_required": shared,
        "fixed_slots": next((k for k in pool.LIMITS if k * n >= uniform), None),
        "shared_slots": next((k for k in pool.LIMITS if k * n >= shared), None),
        "sent": False,
        "may_display": False,
    }
