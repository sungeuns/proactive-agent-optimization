"""Privacy-preserving counts and local encoding sizes for observed price histories."""

import json
import sys
import zlib
from collections import Counter
from functools import lru_cache
from hashlib import sha256
from typing import NamedTuple

from . import catch_renew_feedresume_prior as prior

OUT = prior.OUT.with_name("catch-renew-feedresume-compact.json")
PIN = "fef608dc5efe92e1021846a2cb08cf31fe11386458a3259ef2dfc55880ae2a21"
WIDTH = 14
CODES = {"off": -1, "missing": -2, "unclear": -3, "rules": -4}
MODES = ("current", "full", "changes", "peaks")
EXTRA = ("reverse", "later")
need = prior.need


def code(x):
    return x.price or CODES[x.label]


def changes(now, past):
    """Newest first. The current price is already included in the packet."""
    result = []
    before = now
    for age, value in enumerate(past, 1):
        if value != before:
            result.append((age, value))
        before = value
    return tuple(result)


def peaks(now, past):
    result = []
    maximum = now
    for age, value in enumerate(past, 1):
        if value < 0:
            result.append((age, value))
            break
        if value > maximum:
            result.append((age, value))
            maximum = value
    return tuple(result)


def lookup(now, records, cap, age):
    need(1 <= age <= WIDTH)
    if now < 0:
        return ("off" if now == -1 else "unknown"), 0
    if now > cap:
        return "high", 0
    visits = 0
    for gap, point in records:
        visits += 1
        if gap >= age:
            break
        if point < 0:
            return ("reopened" if point == -1 else "uncertain"), visits
        if point > cap:
            return "new", visits
    return "continuous", visits


class Packet(NamedTuple):
    data: tuple
    records: tuple
    extra: bytes


def encode(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True).encode()


@lru_cache(maxsize=32768)
def packet(head, past):
    v = head[0]
    if v < 0:
        need(not past)
        raw = encode(head)
        return Packet((raw,) * 4, ((),) * 4, b"[]")
    rle = changes(v, past)
    skyline = peaks(v, past)
    full = tuple(enumerate(past, 1))
    base = encode(head)
    suffix = encode(past)
    data = (
        base,
        *(
            base[:-1] + b"," + blob + b"]"
            for blob in (suffix, encode(rle), encode(skyline))
        ),
    )
    return Packet(data, ((), full, rle, skyline), suffix)


def make(seq, t):
    x = seq[t]
    v = code(x)
    if v < 0:
        return packet((v,), ())
    special, limit = x.terms
    return packet(
        (v, int(special), limit),
        tuple(code(q) for q in reversed(seq[t - WIDTH + 1 : t])),
    )


def size(blob):
    return len(blob), len(zlib.compress(blob, 6, wbits=31))


def add(counter, cost, n, reads):
    counter.update(
        requests=n, raw=cost[0], gzip=cost[1], smaller=min(cost), inspected=reads
    )


def account():
    return {
        k: Counter({"requests": 0, "raw": 0, "gzip": 0, "smaller": 0, "inspected": 0})
        for k in MODES + EXTRA
    }


def audit(seq, origin, cap, stats, volume):
    t = origin + WIDTH
    msg = make(seq, t)
    current = seq[t]
    now = code(current)
    path = [prior.relative(seq[origin], cap, p) for p in seq[origin + 1 : t + 1]]
    expected = prior.classify(path)
    if expected in prior.UNKNOWN:
        expected = "unknown"
    stats[expected] += 1
    stats["total"] += 1
    naive, _ = lookup(now, (), cap, WIDTH)
    stats["wrong_current"] += naive != expected
    stats["equal_return"] += current == seq[origin] and naive != expected
    raw_count = 0
    captured = 0
    for mode, payload, records in zip(MODES, msg.data, msg.records, strict=True):
        answer, reads = lookup(now, records, cap, WIDTH)
        if mode != "current":
            need(answer == expected)
        if mode == "full":
            raw_count = reads
        add(volume[mode], size(payload), 1, 1 + reads)
        volume[mode]["history"] += len(records)
        if mode == "full":
            captured = len(records)
    base = size(msg.data[0])
    for k in EXTRA:
        add(volume[k], base, 1, 1)
    if raw_count:
        add(volume["later"], size(msg.extra), 1, raw_count)
        volume["later"]["history"] += captured
        volume["reverse"]["history"] += raw_count
        for age, value in msg.records[1][:raw_count]:
            add(volume["reverse"], size(encode([age, value])), 1, 1)
    # Every integer budget for which this latest price is affordable.
    if now > 0:
        caps = {now} | {x for _, x in msg.records[1] if x > now}
        for limit in caps:
            answers = [lookup(now, r, limit, WIDTH)[0] for r in msg.records[1:]]
            need(len(set(answers)) == 1)
            stats["bands"] += 1


def visit(seq, pct, stats, volume):
    start = next((x.price for x in seq if x.price), None)
    if not start:
        return
    cap = start * pct // 100
    for i in range(1, len(seq)):
        if seq[i - 1].price > cap >= seq[i].price > 0:
            if i + WIDTH < len(seq):
                audit(seq, i, cap, stats, volume)
            return


def public(series):
    out = {k: Counter() for k in MODES}
    for t in range(WIDTH, 43):
        pages = [[] for _ in MODES]
        for seq in series.values():
            if t < 42 and not any(x.label != "missing" for x in seq[: t + 1]):
                continue
            msg = make(seq, t)
            for k, blobs, payload, r in zip(
                MODES, pages, msg.data, msg.records, strict=True
            ):
                blobs.append(payload)
                out[k]["items"] += 1
                out[k]["entries"] += len(r)
                if k in ("full", "changes"):
                    out[k]["reads"] += len(msg.records[1])
                elif k == "peaks":
                    out[k]["reads"] += (
                        r[-1][0] if r and r[-1][1] < 0 else len(msg.records[1])
                    )
                else:
                    out[k]["reads"] += 0
        for mode, items in zip(MODES, pages, strict=True):
            raw, gzip = size(b"[" + b",".join(items) + b"]")
            out[mode].update(raw=raw, gzip=gzip, days=1)
    return out


def capture():
    series = prior.coles_series("colesDaily")
    results = {}
    for pct in (90, 98):
        z = Counter()
        costs = account()
        for seq in series.values():
            visit(seq, pct, z, costs)
        results[str(pct)] = {"status": z, "cost": costs}
        print(pct, z, file=sys.stderr, flush=True)
    return {
        "source": prior.PIN,
        "pairs": results,
        "shop": public(series),
        "zlib": zlib.ZLIB_RUNTIME_VERSION,
        "credit": "libre.net.au Coles CC0 archive. Aggregated simulated encoding sizes, noncommercial research.",
    }


def validate(data):
    need(data["source"] == prior.PIN and set(data["pairs"]) == {"90", "98"})
    book = prior.frozen()["groups"]["colesDaily"]
    for pct, each in data["pairs"].items():
        expected = prior.report(book, int(pct), WIDTH)
        s = each["status"]
        n = s["total"]
        need(n == expected["total"] - expected["outside"])
        for k in ("high", "off", "continuous", "new", "uncertain", "reopened"):
            need(s[k] == expected[k])
        need(s["unknown"] == sum(expected[k] for k in prior.UNKNOWN))
        need(
            s["equal_return"]
            == expected["sameFields"] - expected["sameEpisodeAndFields"]
        )
        need(s["wrong_current"] == expected["ready"] - expected["continuous"])
        costs = each["cost"]
        need(set(costs) == set(MODES + EXTRA))
        for k, z in costs.items():
            need(all(type(v) is int and v >= 0 for v in z.values()))
            need(0 < z["smaller"] <= min(z["raw"], z["gzip"]))
            need(n <= z["inspected"] <= n + z["history"])
            if k in MODES:
                need(z["requests"] == n)
        need(costs["later"]["requests"] == n + expected["ready"])
        need(costs["later"]["history"] == expected["ready"] * (WIDTH - 1))
        need(
            costs["reverse"]["requests"]
            == costs["reverse"]["inspected"]
            == costs["later"]["inspected"]
            == costs["full"]["inspected"]
        )
        need(
            costs["peaks"]["history"]
            <= costs["changes"]["history"]
            <= costs["full"]["history"]
        )
    shop = data["shop"]
    need(set(shop) == set(MODES))
    for z in shop.values():
        need(z["days"] == 29 and z["items"] == shop["current"]["items"])
        need(
            0 < z["gzip"] < z["raw"]
            and z["entries"] <= z["reads"] <= z["items"] * (WIDTH - 1)
        )
    need(
        shop["peaks"]["entries"]
        <= shop["changes"]["entries"]
        <= shop["full"]["entries"]
    )
    return data


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return validate(json.loads(raw))


def main():
    need(sys.argv[1:] in ([], ["--raw"]))
    data = frozen()
    if sys.argv[1:]:
        need(capture() == data)
    print(
        json.dumps(
            {pct: row["status"] for pct, row in data["pairs"].items()}, sort_keys=True
        )
    )


if __name__ == "__main__":
    main()
