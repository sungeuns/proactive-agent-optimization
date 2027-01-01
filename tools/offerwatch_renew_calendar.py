"""Offline sale re-entry comparison. Read one complete public price history on stdin."""

import argparse
import json
import re
import sys

DAY = 86_400_000
LIMIT = 512 * 1024
MAX = 4102444800000
HEADER = "sku,from_ms,to_ms,regular,unit"


def check(condition):
    if not condition:
        raise ValueError("Invalid observation or schedule")


def integer(s):
    check(re.fullmatch("[1-9][0-9]{0,12}", s) is not None and int(s) <= MAX)
    return int(s)


def evenly_spaced(start, review, count):
    check(type(count) is int and 1 <= count <= 6)
    check(type(start) is int and type(review) is int and 0 < start < review <= MAX)
    return [
        start + ((review - start) * n + count) // (count + 1)
        for n in range(1, count + 1)
    ]


def targets(start, end, review):
    """Earliest requested read times. An expired slot cannot be filled in retrospect."""
    check(all(type(t) is int and 0 < t <= MAX for t in (start, end, review)))
    check(start < end < review)
    thirds = evenly_spaced(start, review, 2)
    return {
        "after": [end + DAY],
        "two": [end + DAY, review - DAY],
        "thirds": thirds,
        "early": [end, end + DAY],
    }


def choose(times, start, review, goals):
    points = set()
    for goal in goals:
        if start < goal < review:
            for i in range(1, len(times) - 1):
                if times[i][0] >= goal and times[i][1] < review:
                    points.add(i)
                    break
    return sorted(points)


def validate_times(times):
    check(len(times) >= 2)
    previous = 0
    for left, right in times:
        check(
            type(left) is int and type(right) is int and previous < left <= right <= MAX
        )
        previous = right


def schedule(times, end, review, start=None):
    """Return zero-based row indices. Only the retrospective comparator looks back."""
    validate_times(times)
    start = times[0][0] if start is None else start
    check(start <= times[0][0] and times[0][1] < end < review <= times[-1][0])
    check(times[-2][1] < review)
    middle = list(range(1, len(times) - 1))
    slots = {"current": [], "changed": []}
    for mode, goals in targets(start, end, review).items():
        slots[mode] = choose(times, start, review, goals)
    slots["stop"] = list(slots["two"])
    slots["prior"] = sorted(set(slots["after"] + middle[-1:]))
    slots["all"] = middle
    return slots


COUNTS = (1, 2, 3, 4, 6)


def spacing_targets(start, review):
    return {
        "edges": [start + DAY, review - DAY],
        **{f"even_{n}": evenly_spaced(start, review, n) for n in COUNTS},
    }


def spacing(times, review, start=None):
    validate_times(times)
    start = times[0][0] if start is None else start
    check(start <= times[0][0] and times[-2][1] < review <= times[-1][0])
    slots = {"current": [], "changed": [], "all": list(range(1, len(times) - 1))}
    for name, goals in spacing_targets(start, review).items():
        points = choose(times, start, review, goals)
        slots[name] = points
        if name != "edges":
            slots["stop_" + name] = points
    return slots


def quote(regular, unit):
    """Positive for a discounted unit, negative at regular price. Zero means absent."""
    check(0 < unit <= regular)
    return unit if unit < regular else -unit


def evaluate(paths, slots):
    """Aggregate one market. Every path starts discounted. Insufficient paths cost reads too."""
    rows = {name: {"hit": 0, "outside": 0, "same": 0} for name in slots}
    result = {
        "enrolled": 0,
        "complete": 0,
        "active": 0,
        "eligible": 0,
        "same": 0,
        "methods": rows,
    }
    stopping = {
        k: [0] * len(indices)
        for k, indices in slots.items()
        if k == "stop" or k.startswith("stop_")
    }
    for path in paths:
        check(len(path) == len(slots["all"]) + 2 and path[0] > 0)
        result["enrolled"] += 1
        for name, counts in stopping.items():
            for j, i in enumerate(slots[name]):
                counts[j] += 1
                if path[i] < 0:
                    break
        if 0 in path:
            continue
        result["complete"] += 1
        current = path[-1]
        if current < 0:
            continue
        result["active"] += 1

        def qualifies(indices, path=path, current=current):
            for i in reversed(indices):
                if path[i] < 0:
                    return -path[i] > current
            return False

        eligible = qualifies(slots["all"])
        same = path[0] == current
        result["eligible"] += eligible
        result["same"] += eligible and same
        for name, indices in slots.items():
            if name == "current":
                selected = True
            elif name == "changed":
                selected = not same
            elif name in stopping:
                selected = next(
                    (-path[i] > current for i in indices if path[i] < 0), False
                )
            else:
                selected = qualifies(indices)
            if selected:
                rows[name]["hit" if eligible else "outside"] += 1
                rows[name]["same"] += eligible and same

    n = result["enrolled"]

    def batches(count):
        return (count + 99) // 100

    for name, indices in slots.items():
        counts = stopping.get(name, [n] * len(indices))
        row = rows[name]
        row["missed"] = result["eligible"] - row["hit"]
        row["reads"] = sum(counts)
        row["total_reads"] = 2 * n + row["reads"]
        row["batches"] = sum(batches(m) for m in counts)
        row["total_batches"] = 2 * batches(n) + row["batches"]
    return result


def parse(raw):
    check(type(raw) is bytes and len(raw) <= LIMIT)
    lines = raw.decode("utf-8-sig").replace("\r\n", "\n").removesuffix("\n").split("\n")
    check(3 <= len(lines) <= 5001 and lines[0] == HEADER)
    times, items, regulars = [], {}, {}
    for line in lines[1:]:
        sku, a, b, regular, unit = line.split(",")
        check(re.fullmatch("[A-Za-z0-9_.-]{1,64}", sku) is not None)
        interval = integer(a), integer(b)
        if not times or times[-1] != interval:
            times.append(interval)
        values = items.setdefault(sku, [])
        check(len(items) <= 100 and len(values) == len(times) - 1)
        regulars[sku] = integer(regular)
        values.append(quote(regulars[sku], integer(unit)))
    check(all(len(path) == len(times) for path in items.values()))
    validate_times(times)
    return times, items, regulars


def compare(raw, end, review):
    times, items, _ = parse(raw)
    slots = spacing(times, review) if end is None else schedule(times, end, review)
    score = evaluate((p for p in items.values() if p[0] > 0), slots)
    return {
        "status": "replay",
        "products": len(items),
        "scans": len(times),
        "read_ms": {k: [times[i][0] for i in v] for k, v in slots.items()},
        **score,
    }


def pack(raw):
    """Seller simulation. No enrollment time or interest list is needed."""
    times, items, regulars = parse(raw)
    rows = []
    for sku, path in sorted(items.items()):
        row = [sku, regulars[sku], abs(path[-1])]
        if path[-1] > 0:
            for i in range(len(path) - 2, -1, -1):
                if path[i] < 0:
                    row.extend([*times[i], -path[i]])
                    break
        rows.append(row)
    return json.dumps([*times[-1], rows], separators=(",", ":")).encode("ascii")


def inspect(raw, since, review):
    """Agent simulation. Candidate checks only. The record cannot prove freshness or origin."""
    check(type(raw) is bytes and len(raw) <= LIMIT)
    data = json.loads(raw.decode("ascii"))
    check(type(data) is list and len(data) == 3)
    start, end, rows = data
    check(all(type(t) is int for t in (since, review, start, end)))
    check(0 < since < review <= start <= end <= MAX)
    check(type(rows) is list and 1 <= len(rows) <= 100)
    last = ""
    candidates = []
    for row in rows:
        check(type(row) is list and len(row) in (3, 6))
        sku, regular, unit, *evidence = row
        check(
            type(sku) is str
            and re.fullmatch("[A-Za-z0-9_.-]{1,64}", sku)
            and sku > last
        )
        last = sku
        check(all(type(n) is int and 0 < n <= MAX for n in row[1:]) and unit <= regular)
        if evidence:
            a, b, price = evidence
            check(a <= b < start and unit < regular)
            if a > since and unit < price:
                candidates.append(sku)
    return {"status": "replay", "check": candidates, "products": len(rows)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--end-ms")
    group.add_argument(
        "--spacing",
        action="store_true",
        help="Compare evenly spaced checks without an expiry.",
    )
    group.add_argument(
        "--pack", action="store_true", help="Compact a public CSV on stdin."
    )
    group.add_argument("--since-ms", help="Read a packed list after a private cutoff.")
    parser.add_argument("--review-ms")
    parser.add_argument(
        "--schedule-from-ms", help="Return future targets only. No CSV input."
    )
    args = parser.parse_args()
    try:
        if args.pack:
            check(args.review_ms is None and args.schedule_from_ms is None)
            sys.stdout.buffer.write(pack(sys.stdin.buffer.read(LIMIT + 1)))
            return 0
        check(args.review_ms is not None)
        end = integer(args.end_ms) if args.end_ms is not None else None
        review = integer(args.review_ms)
        if args.since_ms is not None:
            check(args.schedule_from_ms is None)
            out = inspect(
                sys.stdin.buffer.read(LIMIT + 1), integer(args.since_ms), review
            )
        elif args.schedule_from_ms is not None:
            start = integer(args.schedule_from_ms)
            goals = (
                spacing_targets(start, review)
                if end is None
                else targets(start, end, review)
            )
            out = {
                "status": "targets",
                "earliest_ms": {
                    k: sorted({t for t in v if start < t < review})
                    for k, v in goals.items()
                },
            }
        else:
            out = compare(sys.stdin.buffer.read(LIMIT + 1), end, review)
    except (ValueError, OSError, RecursionError):
        print('{"status":"hold"}')
        return 2
    print(json.dumps(out, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
