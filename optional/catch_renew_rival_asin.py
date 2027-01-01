"""Compare a pair of fixed same-ASIN sellers with two independent price watches."""

import argparse
import json
from collections import Counter
from datetime import date
from hashlib import sha256
from itertools import pairwise
from pathlib import Path

from . import catch_finish_history as archive
from . import patrol_history as source

OUT = source.ROOT / "results/measured/catch-renew-rival-asin.json"
PIN = "e539d36d7ac771564b0ad1f20670706edc1e1dfc81a9f343d7ade90a5fd579e5"
START, STOP = [
    (date.fromisoformat(day) - source.DAY0).days for day in source.WINDOWS[2]
]
BLOCKS = range(START * 24, (STOP + 1) * 24, 8)
CAPS = ("higher", "lower", "premium")
WINDOWS = (2, 3, 7)
STATUS = ("full", "product", "absent", "invalid", "scope")


def credit():
    return {
        "archive": source.ZIP_SHA,
        "credit": source.CREDIT
        | {
            "changes": "Paired offers in crawl2.txt, products 25 to 987, first timestamp per hour. Only aggregate simulated counts. No row data or identifiers."
        },
        "datesUTC": list(source.WINDOWS[2]),
        "readers": {
            m.__name__: sha256(Path(m.__file__).read_bytes()).hexdigest()
            for m in (archive, archive.prior, source)
        },
    }


def need(valid):
    if not valid:
        raise ValueError("Invalid paired evidence")


def pair(board):
    """Choose the cheapest initial seller with a comparable peer and the cheapest such peer."""
    groups = {}
    for key, q in board.items():
        if isinstance(q, tuple):
            groups.setdefault(q[2:], []).append((q[0] + q[1], key))
    choices = [sorted(group)[:2] for group in groups.values() if len(group) >= 2]
    if not choices:
        return None
    first, second = min(choices, key=lambda x: (x[0][0], x[1][0], x[0][1], x[1][1]))
    return (first[1], second[1])


def follow(slots, first, keys):
    """Censor permanently at the first failure within each eight-hour registration."""
    scope = slots[first][1][keys[0]][2:]
    rows = []
    for hour in range(first, first + 8):
        if hour not in slots:
            return rows, "product"
        stamp, board = slots[hour]
        need(stamp // 3600 == hour)
        if any(k not in board for k in keys):
            return rows, "absent"
        quotes = [board[k] for k in keys]
        if any(not isinstance(q, tuple) for q in quotes):
            return rows, "invalid"
        if any(q[2:] != scope for q in quotes):
            return rows, "scope"
        rows.append(tuple(q[0] + q[1] for q in quotes))
    return rows, "full"


def adjacent(states):
    """Two-bit mask for currently affordable sellers. Zero means both exceeded the cap."""
    counts = Counter()
    uninterrupted = states[0]
    for before, after in pairwise(states):
        uninterrupted &= after
        arrivals = after & ~before
        counts["edges"] += 1
        if arrivals:
            counts["seller"] += arrivals.bit_count()
            if not before:
                counts["group"] += 1
                counts["extraSimultaneous"] += int(after == 3)
            elif after == 3:
                counts["stayed"] += 1
                counts["neverLeft"] += bool(uninterrupted)
            else:
                counts["swap"] += 1
    return counts


def last_run(times):
    """Retain only the latest uninterrupted stretch ending over the limit."""
    if not times:
        return set()
    end = times[-1]
    start = end
    while start - 1 in times:
        start -= 1
    return set(range(start, end + 1))


def resumed(states):
    """A review at the last slot is admissible only after both were over together."""
    current = states[-1]
    old = states[:-1]
    out = Counter(windows=1)
    if not current:
        return out
    out["current"] = 1
    target = 0 in old
    out["target"] += int(target)
    out["endpoints"] += int(not old[0])
    out["adjacent"] += int(not old[-1])
    out["eitherEdge"] += int(not old[0] or not old[-1])
    out["newInside"] += int(target and bool(old[0]) and bool(old[-1]))
    # Independent maxima of the two sellers may refer to disjoint times.
    a = [v for v, mask in enumerate(old) if not mask & 1]
    b = [v for v, mask in enumerate(old) if not mask & 2]
    out["twoPeaks"] += int(bool(a and b))
    out["peaksFalse"] += int(bool(a and b) and not target)
    out["lastSame"] += int(bool(a and b) and a[-1] == b[-1])
    out["lastOrEdges"] += int(
        not old[0] or not old[-1] or bool(a and b) and a[-1] == b[-1]
    )
    out["lastRunOrEdges"] += int(
        not old[0] or not old[-1] or bool(last_run(a) & last_run(b))
    )
    # Independently compare the exact intersection against the group predicate.
    need(bool(set(a).intersection(b)) == target)
    return out


def summarize(histogram):
    counts = Counter(
        dict.fromkeys(
            (
                "edges",
                "seller",
                "group",
                "stayed",
                "neverLeft",
                "swap",
                "extraSimultaneous",
            ),
            0,
        )
    )
    windows = {
        str(span): Counter(
            dict.fromkeys(
                (
                    "windows",
                    "current",
                    "target",
                    "endpoints",
                    "adjacent",
                    "eitherEdge",
                    "newInside",
                    "twoPeaks",
                    "peaksFalse",
                    "lastSame",
                    "lastOrEdges",
                    "lastRunOrEdges",
                ),
                0,
            )
        )
        for span in WINDOWS
    }
    for states, n in histogram.items():
        for k, v in adjacent(states).items():
            counts[k] += v * n
        for span in WINDOWS:
            for j in range(span, len(states), span):
                for k, v in resumed(states[j - span : j + 1]).items():
                    windows[str(span)][k] += v * n
    return {"steps": dict(counts), "resume": {k: dict(v) for k, v in windows.items()}}


def masks(rows, cap):
    return tuple(int(a <= cap) + 2 * int(b <= cap) for a, b in rows)


def pack(values):
    """One prefix length byte. Initial value then changed offsets and new amounts."""
    need(1 <= len(values) <= 8)
    body = bytearray([len(values)])
    for i, v in enumerate(values):
        need(type(v) is int and 0 < v < 2**32)
        if not i or v != values[i - 1]:
            if i:
                body.append(i)
            body.extend(v.to_bytes(4, "big"))
    return bytes(body)


def unpack(body):
    need(len(body) >= 5 and len(body) % 5 == 0 and 1 <= body[0] <= 8)
    n = body[0]
    prev = -1
    total = None
    values = []
    for j in range(0, len(body), 5):
        start = body[j] if j else 0
        value = int.from_bytes(body[j + 1 : j + 5], "big")
        need(prev < start < n and value > 0 and value != total)
        if j:
            values.extend([total] * (start - prev))
        prev, total = start, value
    return tuple(values + [total] * (n - prev))


def measure():
    pop = Counter(
        dict.fromkeys(("products", "missingStart", "noPair", "registered", "ties"), 0)
    )
    counts = Counter(dict.fromkeys(STATUS, 0))
    length = Counter(dict.fromkeys(map(str, range(1, 9)), 0))
    data = {name: Counter() for name in CAPS}
    distribution = Counter(
        productsWithSeller=0, productsWithGroup=0, maxSeller=0, maxGroup=0
    )
    coding = Counter(fullBytes=0, changeBytes=0)
    for slots in archive.products():
        pop["products"] += 1
        claims = returns = 0
        for start in BLOCKS:
            if start not in slots:
                pop["missingStart"] += 1
                continue
            keys = pair(slots[start][1])
            if not keys:
                pop["noPair"] += 1
                continue
            rows, reason = follow(slots, start, keys)
            low, high = rows[0]
            need(low <= high)
            pop["registered"] += 1
            pop["ties"] += low == high
            counts[reason] += 1
            length[str(len(rows))] += 1
            for values in zip(*rows, strict=True):
                body = pack(values)
                need(unpack(body) == values)
                coding["fullBytes"] += 1 + 4 * len(values)
                coding["changeBytes"] += len(body)
            for name, limit in zip(CAPS, (high, low, high * 101 // 100), strict=True):
                bits = masks(rows, limit)
                data[name][bits] += 1
                if name == "higher":
                    x = adjacent(bits)
                    claims += x["seller"]
                    returns += x["group"]
        distribution["productsWithSeller"] += bool(claims)
        distribution["productsWithGroup"] += bool(returns)
        distribution["maxSeller"] = max(distribution["maxSeller"], claims)
        distribution["maxGroup"] = max(distribution["maxGroup"], returns)
    return {
        "source": credit(),
        "population": dict(pop),
        "censor": dict(counts),
        "hours": dict(length),
        "higherByProduct": dict(distribution),
        "encoding": dict(coding),
        "comparisons": {k: summarize(v) for k, v in data.items()},
    }


def validate(result):
    need(result["source"] == credit())
    p = result["population"]
    c = result["censor"]
    by_len = result["hours"]
    product = result["higherByProduct"]
    coding = result["encoding"]
    for row in [p, c, by_len, product, coding]:
        need(all(type(v) is int and v >= 0 for v in row.values()))
    need(p["products"] == archive.PRODUCTS and len(BLOCKS) == 126)
    need(
        p["products"] * len(BLOCKS) == p["missingStart"] + p["noPair"] + p["registered"]
    )
    need(set(c) == set(STATUS) and set(by_len) == set(map(str, range(1, 9))))
    need(
        sum(c.values()) == sum(by_len.values()) == p["registered"]
        and c["full"] == by_len["8"]
    )
    need(0 <= p["ties"] <= p["registered"] and set(result["comparisons"]) == set(CAPS))
    need(
        coding["fullBytes"] == sum((1 + 4 * int(k)) * 2 * v for k, v in by_len.items())
    )
    need(
        10 * p["registered"]
        <= coding["changeBytes"]
        <= (coding["fullBytes"] - 2 * p["registered"]) * 5 // 4
    )
    need(coding["changeBytes"] % 5 == 0)
    need(product["productsWithGroup"] <= product["productsWithSeller"] <= p["products"])
    for k in ("Seller", "Group"):
        total = result["comparisons"]["higher"]["steps"][k.lower()]
        need(
            product["max" + k]
            <= total
            <= product["max" + k] * product["productsWith" + k]
        )
    for case in result["comparisons"].values():
        x = case["steps"]
        need(all(type(v) is int and v >= 0 for v in x.values()))
        need(x["edges"] == sum((int(k) - 1) * v for k, v in by_len.items()))
        need(
            x["seller"] == x["group"] + x["stayed"] + x["swap"] + x["extraSimultaneous"]
        )
        need(x["neverLeft"] <= x["stayed"] and x["extraSimultaneous"] <= x["group"])
        need(x["seller"] <= 2 * x["edges"])
        need(set(case["resume"]) == set(map(str, WINDOWS)))
        for span, y in case["resume"].items():
            need(all(type(v) is int and v >= 0 for v in y.values()))
            need(
                y["windows"]
                == sum(((int(k) - 1) // int(span)) * v for k, v in by_len.items())
            )
            need(
                y["windows"]
                >= y["current"]
                >= y["twoPeaks"]
                == y["target"] + y["peaksFalse"]
            )
            need(y["target"] == y["eitherEdge"] + y["newInside"])
            need(
                max(y["endpoints"], y["adjacent"])
                <= y["eitherEdge"]
                <= y["endpoints"] + y["adjacent"]
            )
            need(
                max(y["eitherEdge"], y["lastSame"])
                <= y["lastOrEdges"]
                <= y["lastRunOrEdges"]
                <= y["target"]
            )
            if span == "2":
                need(not y["newInside"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    result = json.loads(raw)
    validate(result)
    if args.replay:
        need(result == measure())
    print(
        "Same ASIN",
        result["population"]["registered"],
        result["comparisons"]["higher"]["steps"],
    )


if __name__ == "__main__":
    main()
