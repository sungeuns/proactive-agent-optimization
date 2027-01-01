"""Compare two single-SKU response bodies at identical public metadata and integer thresholds."""

import argparse
import json
import zlib
from collections import Counter, defaultdict, deque
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

from tools import offerwatch_renew_firstreturn as app

from . import catch_renew_firstreturn_tail as tail
from . import catch_renew_firstwire_trace as trace

NAME = "catch-renew-firstreturn-size"
PLAN = trace.d.ROOT / f"research/{NAME}-plan.ko.md"
OUT = trace.d.ROOT / f"results/{NAME}.json"
PLAN_PIN = "ec183b374d7ccbe8576fbb18cc9da9058b49f8b3a74919a2090b68deb05163e1"
PIN = "395bf7b2447f352a9ec140e538650dca8576a9f0cb020c980503f531f6f9e467"
GAPS = (28800, 86400, 259200, 604800)
need = trace.need


def encode(record):
    return json.dumps(record, separators=(",", ":"), ensure_ascii=True).encode()


def zipped(raw):
    codec = zlib.compressobj(level=9, wbits=31)
    return len(codec.compress(raw) + codec.flush())


def compare(prices, unit):
    need(unit in ("KRW", "USD") and len(prices) >= 2)
    values = list(prices)
    page = app.publish("demo", "OW-D", 1, values)
    # Only compare integer predicates with the kit. No cart, conversion, or claim of a USD feed.
    caps = {p + d for p in values for d in (-1, 0, 1) if p + d > 0}
    checks = Counter()
    for idx, prior in enumerate(values[:-1]):
        peak = max(values[idx:])
        for cap in caps:
            expected = (
                "above" if values[-1] > cap else "check" if peak > cap else "same"
            )
            decision = app.candidate(("demo", "OW-D", idx + 1, prior, cap, True), page)
            need(expected == decision)
            checks[expected] += 1
    summary = page | {"currency": unit}
    dense = {k: summary[k] for k in ("store", "sku", "currency", "first", "last")} | {
        "prices": values
    }
    full, compact = encode(dense), encode(summary)
    if unit == "KRW":
        need(compact == app.encode(page).encode())
    a, b = zipped(full), zipped(compact)
    return Counter(
        count=1,
        entries=len(values),
        higher=len(page["higher"]),
        full=len(full),
        summary=len(compact),
        fullGzip=a,
        summaryGzip=b,
        fullWins=int(len(full) < len(compact)),
        summaryWins=int(len(compact) < len(full)),
        fullGzipWins=int(a < b),
        summaryGzipWins=int(b < a),
        above=checks["above"],
        check=checks["check"],
        same=checks["same"],
    )


def synthetic():
    rows = {
        "fresh": [120000, 120000, 105000],
        "again": [105000, 120000, 105000],
        "same": [105000, 104000, 105000],
    }
    for n in (2, 4, 8, 16, 32, 64, 128):
        rows[f"wave/{n}"] = [120000, 105000] * (n // 2)
        rows[f"down/{n}"] = [120000 - i for i in range(n)]
    return {k: compare(v, "KRW") for k, v in rows.items()}


def sequence(history, start):
    row = []
    for t, p in reversed(history):
        if not p:
            break
        row.append(p)
        if t <= start:
            return tuple(reversed(row))
    return None


def derive(path):
    digest = sha256()
    history = defaultdict(deque)
    data = {str(s): {"all": Counter(), "lengths": {}} for s in GAPS}
    # Cache duplicate values only inside the replay.
    cached = lru_cache(maxsize=8192)(compare)
    with path.open("rb") as f:
        for line in f:
            digest.update(line)
            if b"\tP\t" not in line and b"\tD\t" not in line:
                continue
            ts, tag, key, amount, _ = line.split()
            at = int(ts)
            h = history[key]
            if tag == b"P":
                h.append((at, int(amount)))
                while len(h) > 1 and h[1][0] <= at - GAPS[-1]:
                    h.popleft()
                continue
            need(h[-1] == (at, int(amount)))
            for gap in GAPS:
                seq = sequence(h, at - gap)
                if seq is None:
                    continue
                counts = cached(seq, "USD")
                row = data[str(gap)]
                row["all"].update(counts)
                row["lengths"].setdefault(str(len(seq)), Counter()).update(counts)
    cached.cache_clear()
    need(digest.hexdigest() == trace.frozen()["sha256"])
    return {
        "trace": digest.hexdigest(),
        "plan": PLAN_PIN,
        "paths": data,
        "samples": synthetic(),
    }


def validate(data):
    need(sha256(PLAN.read_bytes()).hexdigest() == PLAN_PIN == data["plan"])
    need(data["trace"] == trace.frozen()["sha256"])
    need(set(data["paths"]) == set(map(str, GAPS)))
    counts = tail.frozen()["paths"]
    for gap, row in data["paths"].items():
        total = Counter()
        for length, r in row["lengths"].items():
            n = int(length)
            need(all(type(x) is int and x >= 0 for x in r.values()))
            need(
                n >= 2
                and r["entries"] == r["count"] * n
                and r["count"] <= r["higher"] <= r["entries"] - r["count"]
            )
            need(r["above"] + r["same"] + r["check"] >= r["count"] * (n - 1))
            need(
                r["fullWins"] + r["summaryWins"] <= r["count"]
                and r["fullGzipWins"] + r["summaryGzipWins"] <= r["count"]
            )
            total.update(r)
        need(
            dict(total) == row["all"]
            and total["count"] == counts[gap]["all"]["continuous"]
        )
    need(data["samples"] == synthetic())
    return data


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return validate(json.loads(raw))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", type=Path)
    args = parser.parse_args()
    data = frozen()
    if args.trace:
        need(derive(args.trace) == data)
    print("same-SKU JSON  N  bytes(full,summary)  gzip(full,summary)  equal decisions")
    for key, row in data["paths"].items():
        r = row["all"]
        print(
            key,
            r["count"],
            r["full"],
            r["summary"],
            r["fullGzip"],
            r["summaryGzip"],
            r["above"] + r["check"] + r["same"],
        )


if __name__ == "__main__":
    main()
