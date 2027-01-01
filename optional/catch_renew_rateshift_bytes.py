"""One subscriber's response bodies under different disclosure and churn assumptions."""

import gzip
import json
import random
import sys
import zlib
from dataclasses import replace
from pathlib import Path

from tools import offerwatch_renew_rateshift as feed

OUT = (
    Path(__file__).resolve().parents[1]
    / "results/measured/catch-renew-rateshift-bytes.json"
)
CYCLES = 12


def sheets(size, stride, changes, cycles=CYCLES):
    """Both populations stay in their original bands across unit-price edits."""
    if size < 24 or size % 24 or stride not in (1, 24) or not 0 <= changes <= size:
        raise ValueError("Invalid synthetic catalog")
    width = max(3, len(str(size - 1)))
    rng = random.Random(96001)
    skus = [f"RS-{i:0{width}d}" for i in range(size)]
    prices = {}
    for i in range(cycles + 1):
        for j in range(size) if not i else rng.sample(range(size), changes):
            low = 95000 if j % stride == 0 else 90000
            sku = skus[j]
            price = rng.randrange(low, low + 5000)
            if price == prices.get(sku):
                price = low + (price - low + 1) % 5000
            prices[sku] = price
        yield feed.Sheet(
            "lab",
            "63122",
            1 + i,
            4000,
            95000 if i % 2 else 100000,
            tuple(sorted(prices.items())),
        )


def cost(frames):
    """Independent members. No socket addressing, headers or coding flags."""
    n = plain = compressed = chosen = 0
    for frame in frames:
        n += 1
        a = len(frame)
        b = len(gzip.compress(frame, compresslevel=6, mtime=0))
        plain += a
        compressed += b
        chosen += min(a, b)
    return n, plain, compressed, chosen


def totals(sheet):
    return [
        value + (sheet.fee if value < sheet.free else 0) for _, value in sheet.prices
    ]


def exact(old, current, due, full):
    if old is None:
        old = replace(current, revision=0)
        full = True
    raw = feed.publish(feed.packet(old, current, due, full=full), "json")
    if feed.accept(old, raw, "json", due - 1) != (current, due):
        raise ValueError("RateShift sheet mismatch")
    return cost([raw])


def grouped(before, after, prefix, always):
    """Ordered, reliable stream. Slot order and context fixed before registration."""
    changes = {str(j): v for j, v in enumerate(after) if not before or v != before[j]}
    if not changes and not always:
        return cost([])
    # Dense totals or sparse index-to-value object, whichever encodes shorter.
    options = [after, changes] if before else [after]
    costs = []
    for option in options:
        raw = feed.canonical([*prefix, option])
        *ctx, payload = json.loads(raw)
        if isinstance(payload, list):
            got = payload
        else:
            got = before.copy()
            for k, v in payload.items():
                got[int(k)] = v
        if ctx != prefix or got != after:
            raise ValueError("Incomplete group vector")
        costs.append(cost([raw]))
    # Each encoding column optimizes the choice independently.
    return tuple(map(min, zip(*costs)))


def expiry(current):
    return 1798614000000 + current.revision * 60000


def sample(old, current, public):
    due = expiry(current)
    head = [current.revision, due]
    units = [p for _, p in current.prices]
    prior = [p for _, p in old.prices] if old else []
    stats = {
        "patch": exact(old, current, due, False),
        "ruleVector": grouped(prior, units, [*head, current.free], True),
    }
    if public:
        stats["full"] = (
            stats["patch"] if old is None else exact(old, current, due, True)
        )
    else:
        now = totals(current)
        before = totals(old) if old else []
        stats["onePerItem"] = cost(
            feed.canonical([*head, v])
            for j, v in enumerate(now)
            if not before or v != before[j]
        )
        stats["totalVector"] = grouped(before, now, head, False)
    return stats


def series(history, public):
    old = None
    for i, current in enumerate(history):
        now = sample(old, current, public)
        if i == 0:
            by_method = {k: [list(row), [0] * 4] for k, row in now.items()}
        else:
            for key, row in now.items():
                warm = by_method[key][1]
                for j, value in enumerate(row):
                    warm[j] += value
        old = current
    return by_method


def boundary(ledger, patch):
    """All prefixes, no monotone-size assumption for compressed streams."""
    events = [([s.revision, expiry(s)], totals(s)) for s in ledger]
    counts = []
    for width in range(1, len(ledger[0].prices) + 1):
        before = []
        sizes = []
        for head, all_prices in events:
            after = all_prices[:width]
            sizes.append(grouped(before, after, head, False)[-1])
            before = after
        counts.append((width, sizes[0], sum(sizes[1:])))
    output = {}
    for label, cold in (("updates", False), ("includingRegistration", True)):
        cap = patch[1][-1] + cold * patch[0][-1]
        smaller = [row for row in counts if row[2] + cold * row[1] > cap]
        output[label] = {
            "prefixesWherePatchSmaller": len(smaller),
            "firstSmaller": list(smaller[0]) if smaller else None,
            "lastNoBetter": next(
                (
                    list(row)
                    for row in reversed(counts)
                    if row[2] + cold * row[1] <= cap
                ),
                None,
            ),
        }
    return output


def study(size, stride, changes):
    ledger = list(sheets(size, stride, changes))
    public = series(ledger, True)
    counts = {"1": slice(1), "5": slice(5), "24": slice(24), "all": slice(size)}
    if size == 24:
        del counts["24"]
    if stride > 1:
        counts["outside"] = slice(1, 2)
    clients = {
        k: series((replace(s, prices=s.prices[part]) for s in ledger), False)
        for k, part in counts.items()
    }
    for name in ("patch", "ruleVector"):
        if public[name] != clients["all"][name]:
            raise ValueError("Unexpected difference on identical audiences")
    result = {
        "size": size,
        "inBand": size // stride,
        "editsPerUpdate": changes,
        "public": public,
        "subscribed": clients,
    }
    if size == 240 and not changes:
        result["prefixesAgainstTotalVector"] = boundary(ledger, public["patch"])
    return result


def report():
    return {
        "schema": "RateShift body bytes. Each pair is one registration then sum of subsequent updates.",
        "updates": CYCLES,
        "columns": ["messages", "rawBytes", "gzipBytes", "minBytesPerMessageSummed"],
        "gzip": {"level": 6, "zlib": zlib.ZLIB_RUNTIME_VERSION},
        "cases": [
            study(n, stride, k)
            for n in (24, 240, 2400)
            for stride in (1, 24)
            for k in (0, n // 12, n)
        ],
    }


def check(data, path=OUT):
    if feed.canonical(data) + b"\n" != path.read_bytes():
        raise ValueError(
            "Byte totals differ. Check the Python zlib version and seller protocol."
        )


def check_replay(measured, path=OUT):
    """Compare all sizes and prefix boundaries against the original capture."""
    runtime = zlib.ZLIB_RUNTIME_VERSION
    if measured["gzip"]["zlib"] != runtime:
        raise ValueError("Incorrect replay runtime")
    if feed.canonical(measured) + b"\n" == path.read_bytes():
        return
    # Only the runtime label describes the machine that captured the file.
    # Keep the historical label pinned and compare every other byte exactly.
    original = "1.3.2"
    check({**measured, "gzip": {**measured["gzip"], "zlib": original}}, path)
    if runtime != original:
        print(f"Recorded with zlib {original}. All sizes reproduced with {runtime}.")


if __name__ == "__main__":
    measured = report()
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(feed.canonical(measured) + b"\n")
        check(measured)
    elif sys.argv[1:]:
        raise SystemExit("Use no arguments to verify or --write to create a new result")
    else:
        check_replay(measured)
    print(
        len(measured["cases"]),
        "catalog trials and",
        sum(len(c["subscribed"]) for c in measured["cases"]),
        "subscription comparisons verified",
    )
