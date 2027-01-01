"""Compare one public range with trusted ordered integer histories, offline.

The three binary controls share only a tag, ordinals, count and endpoint
times in UTC seconds. They assume a stable SKU order, fixed terms, complete
one-second cadence and trusted source. These are research codecs, not inputs
to the device. The JSON also binds the catalog, terms, series and endpoints.
CSV includes every file, even the registration sheet. Each body is one
batch, excluding transport, private registration, carts and acknowledgments.
"""

import argparse
import gzip
import json
from datetime import UTC, datetime
from itertools import pairwise, product
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import lantern_latch_pulse_gap as g
from tools.lantern_latch_pulse_pace_hint import _put, _take
from tools.sale_times import require, unique

from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest

STEM = "lantern-latch-pulse-gap-cost"
PLAN = ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "dad720dd1fa690ba5a649230853b9b9183f86986fc93127822c1b93fc4f03e87"
PIN = "de0c1b19a7b626ef47dd653bf6c4a3ee711e7cb7e675e2398d9ef8a675b96aa5"
SIZES, SHEETS = (1, 10), (2, 33, 257, 4097)
PATTERNS = ("flat", "toggle", "fall")
TAGS = {"changes": b"D", "peaks": b"P", "maxima": b"M"}
ARMS = ("csv", *TAGS, "json")
SERIES, CAP, FEE, FIRST = "Coast", 100000, 4000, 1735689600
SPEC = {
    "first_utc_second": FIRST,
    "interval_seconds": 1,
    "shipping_krw": FEE,
    "private_cap_krw": CAP,
    "series": SERIES,
    "max_chunk_transitions": 32,
    "flat": "All totals 99000.",
    "toggle": "Start at 99000. Flip one SKU in round-robin order between 99000 and 102000 each second.",
    "fall": "Each item starts at 100000 + floor(sheets/2) and drops one won per second.",
    "body": "Smaller of raw and gzip level 6 for one batch. CSV includes enrollment. No transport or carts.",
    "controls": "Trusted fixed order and terms. ULEB128 for ordinals, count, UTC endpoint seconds and data.",
    "changes": "Per SKU signed price deltas and step gaps from registered total. All changes recoverable.",
    "peaks": "Sparse strict suffix maxima with time and price differences. Exact active entry, no ended history.",
    "maxima": "Each final amount and signed difference to maximum before final. No exact origin guarantee.",
    "json": "Actual public summary with series, item keys, identity and endpoint digests. Recheck only.",
}


def scenario(size, sheets, pattern):
    require(size in SIZES and sheets in SHEETS and pattern in PATTERNS)
    prices = [99000] * size
    yield tuple(prices) if pattern != "fall" else (CAP + sheets // 2,) * size
    for t in range(1, sheets):
        if pattern == "toggle":
            i = (t - 1) % size
            prices[i] = 102000 if prices[i] == 99000 else 99000
        elif pattern == "fall":
            prices = [CAP + sheets // 2 - t] * size
        yield tuple(prices)


def sheet(keys, index, prices):
    stamp = datetime.fromtimestamp(FIRST + index, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = ["id,price,shipping,availability,observed_at"]
    rows.extend(
        f"{k},{v - FEE} KRW,KR:::{FEE} KRW,in_stock,{stamp}"
        for k, v in zip(keys, prices, strict=True)
    )
    return ("\n".join(rows) + "\n").encode()


def scan(columns):
    """Independent full scan. An entry still open at the end counts once."""
    episodes = 0
    active = {}
    for i, col in enumerate(columns):
        for seq, (before, now) in enumerate(pairwise(col), 2):
            if before > CAP >= now:
                episodes += 1
                active[i] = seq
            elif now > CAP:
                active.pop(i, None)
    return episodes, active


def signed(n):
    return 2 * n if n >= 0 else -2 * n - 1


def unpack(n):
    return n // 2 if n % 2 == 0 else -(n // 2) - 1


def integers(arm, columns):
    """No 32-step clipping here. A descending path can retain every price."""
    n = len(columns[0])
    out = bytearray(TAGS[arm])

    def emit(*values):
        for v in values:
            _put(out, v)

    emit(1, n, len(columns), FIRST, FIRST + n - 1)
    max_values = 0
    if arm == "peaks":
        emit(sum(max(col) > col[-1] for col in columns))
    for i, col in enumerate(columns):
        require(len(col) == n)
        if arm == "changes":
            edits = [t for t in range(1, n) if col[t] != col[t - 1]]
            emit(len(edits))
            previous = 0
            for t in edits:
                emit(t - previous, signed(col[t] - col[t - 1]))
                previous = t
            fields = len(edits)
        elif arm == "peaks":
            last = n - 1
            pairs = []
            for j in range(n - 2, -1, -1):
                if col[j] > col[last]:
                    pairs.append((last - j, col[j] - col[last]))
                    last = j
            if not pairs:
                continue
            emit(i, col[-1], len(pairs))
            for pair in pairs:
                emit(*pair)
            fields = 1 + len(pairs)
        else:
            emit(col[-1], signed(max(col[:-1]) - col[-1]))
            fields = 2
        max_values = max(max_values, fields)
    return bytes(out), max_values


def recover(arm, raw, columns):
    """Read back controls and verify represented information against the input."""
    n = len(columns[0])
    pos = 1

    def take():
        nonlocal pos
        value, pos = _take(raw, pos)
        return value

    require(raw[:1] == TAGS[arm])
    exact([take() for _ in range(5)], [1, n, len(columns), FIRST, FIRST + n - 1])
    matched = {}
    if arm == "changes":
        recovered = []
        for col in columns:
            values = [col[0]]
            count = take()
            require(count < n)
            for _ in range(count):
                gap, diff = take(), unpack(take())
                require(0 < gap <= n - len(values) and diff != 0)
                values.extend([values[-1]] * (gap - 1))
                values.append(values[-1] + diff)
            values.extend([values[-1]] * (n - len(values)))
            require(tuple(values) == col)
            recovered.append(tuple(values))
        matched = scan(recovered)[1]
    elif arm == "peaks":
        last = -1
        count = take()
        require(count <= len(columns))
        for _ in range(count):
            i, current, depth = take(), take(), take()
            require(last < i < len(columns) and 0 < depth < n)
            col = columns[i]
            require(current == col[-1])
            seq, price = n, current
            for _ in range(depth):
                gap, rise = take(), take()
                require(0 < gap < seq and rise > 0)
                # Every bypassed observation is dominated by the nearer peak.
                require(all(v <= price for v in col[seq - gap : seq - 1]))
                seq -= gap
                price += rise
                require(col[seq - 1] == price)
                if current <= CAP < price:
                    matched.setdefault(i, seq + 1)
            require(all(v <= price for v in col[: seq - 1]))
            last = i
        require(count == sum(max(col) > col[-1] for col in columns))
    else:
        for i, col in enumerate(columns):
            current = take()
            peak = current + unpack(take())
            require(current == col[-1] and peak == max(col[:-1]))
            if current <= CAP < peak:
                matched[i] = None
    require(pos == len(raw))
    return matched


def costs(payload, values):
    size = len(payload)
    zipped = len(gzip.compress(payload, compresslevel=6, mtime=0))
    return {
        "raw": size,
        "gzip": zipped,
        "body": min(size, zipped),
        "max_values": values,
    }


def exchange(keys, raws, expected):
    direct = g.build(SERIES, 1, iter(raws))
    pieces = [
        g.build(SERIES, i + 1, iter(raws[i : i + 33]))
        for i in range(0, len(raws) - 1, 32)
    ]
    combined = g.merge(pieces) if len(pieces) > 1 else pieces[0]
    require(direct == combined)
    with TemporaryDirectory() as folder:
        db = Path(folder) / "watch.db"
        enrolled = g.enroll(db, SERIES, 1, dict.fromkeys(keys, CAP), raws[0])
        require(not enrolled["pending"] and not enrolled["new"])
        reply = g.review(db, len(raws), combined)
        exact(reply["through"], len(raws))
        exact(reply["status"], "updated")
        exact(reply["pending"], expected)
        exact(reply["new"], sorted(expected))
        exact(reply["may_display"], False)
        exact(reply["sent"], False)
    return direct, len(pieces)


def measure_row(size, sheets, pattern):
    keys = [f"SKU{i:04d}" for i in range(size)]
    frames = list(scenario(size, sheets, pattern))
    columns = list(zip(*frames, strict=True))
    episodes, active = scan(columns)
    endpoint = {i for i, col in enumerate(columns) if col[0] > CAP >= col[-1]}
    require(endpoint <= active.keys())
    raws = [sheet(keys, t, prices) for t, prices in enumerate(frames)]
    expected = {keys[i]: {"total": columns[i][-1], "seen_at": sheets} for i in active}
    blob, parts = exchange(keys, raws, expected)
    arms = {"csv": costs(b"".join(raws), sheets), "json": costs(blob, 2)}
    for arm in TAGS:
        payload, values = integers(arm, columns)
        matched = recover(arm, payload, columns)
        require(set(matched) == set(active))
        if arm != "maxima":
            exact(matched, active)
        arms[arm] = costs(payload, values)
    return {
        "size": size,
        "sheets": sheets,
        "pattern": pattern,
        "parts": parts,
        "episodes": episodes,
        "ended": episodes - len(active),
        "active": len(active),
        "endpoint": len(endpoint),
        "recovered": len(expected),
        "arms": arms,
        "csv_sha256": digest(b"".join(raws)),
        "json_sha256": digest(blob),
    }


def measure():
    require(digest(PLAN.read_bytes()) == PLAN_SHA)
    rows = [measure_row(*case) for case in product(SIZES, SHEETS, PATTERNS)]
    doc = {"plan": PLAN_SHA, "spec": SPEC, "rows": rows}
    check(doc)
    return doc


def check(doc):
    require(digest(PLAN.read_bytes()) == PLAN_SHA == doc["plan"])
    exact(doc["spec"], SPEC)
    for row, case in zip(doc["rows"], product(SIZES, SHEETS, PATTERNS), strict=True):
        size, n, pattern = case
        exact((row["size"], row["sheets"], row["pattern"]), case)
        exact(row["parts"], (n + 30) // 32)
        changes = [(n - 1 + size - 1 - i) // size for i in range(size)]
        if pattern == "fall":
            entries = active = endpoint = size
            fields = (n, n - 1, n)
        elif pattern == "flat":
            entries = active = endpoint = 0
            fields = (n, 0, 0)
        else:
            entries = sum(t // 2 for t in changes)
            active = sum(t >= 2 and t % 2 == 0 for t in changes)
            endpoint = 0
            fields = (n, max(changes), 2 if active else 0)
        exact(
            [row[k] for k in ("episodes", "ended", "active", "endpoint", "recovered")],
            [entries, entries - active, active, endpoint, active],
        )
        exact(sorted(row["arms"]), sorted(ARMS))
        for k, expected in zip(ARMS, (*fields, 2, 2), strict=True):
            arm = row["arms"][k]
            exact(arm["max_values"], expected)
            require(all(type(x) is int and x > 0 for x in (arm["raw"], arm["gzip"])))
            exact(arm["body"], min(arm["raw"], arm["gzip"]))
        for key in ("csv_sha256", "json_sha256"):
            value = row[key]
            require(len(value) == 64 and bytes.fromhex(value).hex() == value)


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(digest(raw) == PIN and canonical(doc) == raw)
    check(doc)
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    for option in ("measure", "verify", "replay"):
        mode.add_argument("--" + option, action="store_true")
    args = parser.parse_args()
    if args.measure:
        require(FILE.resolve() == FILE and not FILE.exists())
        data = canonical(measure())
        with FILE.open("xb") as stream:
            stream.write(data)
        print(len(data), digest(data))
    else:
        saved = read()
        if args.replay:
            exact(measure(), saved)
        print(len(saved["rows"]), "synthetic price histories verified")
