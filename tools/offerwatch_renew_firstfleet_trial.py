"""Offline catalog publisher and reader planner. No order or notification transport."""

import argparse
import json
import re
import sys
from pathlib import Path

from . import offerwatch_renew_firstfleet_public as public

need = public.need
HEADER = "seq,at,sku,price,shipping,until"
MAX = 4 * 1024 * 1024
PATTERNS = ("focus", "near", "spread", "all", "mixed")


def example(n=256):
    lines = [HEADER]
    for seq, offset in enumerate((0, 10, 11), 1):
        for i in range(n):
            lines.append(
                f"{seq},{1900000000 + offset},ITEM-{i:03d},95000,{5000 + int(seq == 2)},1900000120"
            )
    return ("\n".join(lines) + "\n").encode()


def read(raw):
    need(type(raw) is bytes and 0 < len(raw) <= MAX)
    lines = raw.decode("utf-8-sig").replace("\r\n", "\n").removesuffix("\n").split("\n")
    need(2 <= len(lines) <= 50001 and lines[0] == HEADER)
    history = {}
    board = stamp = count = 0
    for line in lines[1:]:
        s, t, sku, p, f, u = line.split(",")
        public.app.base.label(sku)
        nums = s, t, p, f, u
        need(all(re.fullmatch("0|[1-9][0-9]{0,9}", v) for v in nums))
        row = list(map(int, nums))
        seq, at, _, _, end = row
        public.app.check_row(row, sku)
        need(seq <= 500 and end <= 4102444800)
        if seq != board:
            need(seq == board + 1 and at >= stamp and count == len(history))
            board, stamp, count = seq, at, 0
        need(at == stamp)
        if board == 1:
            need(sku not in history and len(history) < 1000)
            history[sku] = []
        need(sku in history and len(history[sku]) == board - 1)
        history[sku].append(row)
        count += 1
    need(count == len(history))
    return dict(sorted(history.items()))


def publish(history):
    return [
        public.signal.publish({"sku": sku, "currency": "KRW", "rows": rows})
        for sku, rows in history.items()
    ]


def targets(n, count, pattern):
    public.app.number(n, 1001)
    public.app.number(count, 1001)
    need(pattern in PATTERNS)
    if pattern == "mixed":
        core = min(count, n) // 2
        tail = min(n - core, count - core, 16)
        return list(range(core)) + [core + i * (n - core) // tail for i in range(tail)]
    k = min(n, count, {"focus": 1, "near": 16, "spread": 16, "all": n}[pattern])
    return [i * n // k if pattern == "spread" else i for i in range(k)]


def fixed(indices, size):
    return [(size, g) for g in sorted({i // size for i in indices})]


def plan(n, indices, overhead=300, row=145, cap=1000):
    """Minimum estimated cost cover of aligned, disjoint ranges. No per-product quotes."""
    public.app.number(n, 1001)
    public.app.number(overhead, 10**8, 0)
    public.app.number(row, 10**8)
    public.app.number(cap, 1001)
    chosen = set(indices)
    need(all(type(i) is int and 0 <= i < n for i in chosen))
    sizes = sorted({1, 10, 100, n})
    cost = [0] * (n + 1)
    links = {}
    for i in reversed(range(n)):
        candidates = []
        if i not in chosen:
            candidates.append((cost[i + 1], i + 1, 0))
        for size in sizes:
            if i % size or size > cap:
                continue
            end = min(i + size, n)
            candidates.append((cost[end] + overhead + row * (end - i), end, size))
        cost[i], end, size = min(candidates)
        links[i] = (end, size)
    i = 0
    result = []
    while i < n:
        end, size = links[i]
        if size:
            result.append((size, i // size))
        i = end
    return result


def count_rows(n, parts):
    return sum(min(n - g * size, size) for size, g in parts)


def compare(history, count, pattern, overhead, limit, sku=None, delay=0):
    n = len(history)
    indices = targets(n, count, pattern)
    variants = {str(k): fixed(indices, k) for k in (1, 10, 100, n)}
    variants["adaptive"] = plan(n, indices, overhead)
    stats = {
        name: {
            "gets": len(parts),
            "rows": count_rows(n, parts),
            "extra": count_rows(n, parts) - len(indices),
        }
        for name, parts in variants.items()
    }
    items = publish(history)
    public.app.number(limit, 2000000001)
    public.app.number(delay, 4102444801, 0)
    sku = sku if sku is not None else items[indices[0]]["sku"]
    rows = history[sku]
    latest = rows[-1]
    over = max(sum(r[2:4]) for r in rows)
    eligible = latest[1] + delay < latest[4] and sum(latest[2:4]) <= limit < over
    return {
        "products": n,
        "editions": len(rows),
        "watches": count,
        "distinct": len(indices),
        "stats": stats,
        "plan": [{"size": size, "page": group} for size, group in variants["adaptive"]],
        "example": {
            "sku": sku,
            "limit": limit,
            "peak": over,
            "now": sum(latest[2:4]),
            "wouldCheckPrivateCart": eligible,
        },
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--csv", type=Path)
    p.add_argument("--emit", choices=["csv", *public.MEDIA])
    p.add_argument("--size", type=int, default=100)
    p.add_argument("--page", type=int, default=0)
    p.add_argument("--shop", default="trial")
    p.add_argument("--pattern", choices=PATTERNS, default="mixed")
    p.add_argument("--count", type=int, default=256)
    p.add_argument("--overhead", type=int, default=300)
    p.add_argument("--limit", type=int, default=100000)
    p.add_argument("--delay", type=int, default=0)
    p.add_argument("--sku")
    args = p.parse_args()
    try:
        if args.csv:
            with args.csv.open("rb") as f:
                raw = f.read(MAX + 1)
        else:
            raw = example()
        h = read(raw)
        if args.emit == "csv":
            need(not args.csv)
            sys.stdout.buffer.write(raw)
        elif args.emit:
            pages = public.groups(args.shop, publish(h), args.size)
            sys.stdout.buffer.write(
                public.text(pages[str(args.page)], args.emit).encode()
            )
        else:
            result = compare(
                h,
                args.count,
                args.pattern,
                args.overhead,
                args.limit,
                args.sku,
                args.delay,
            )
            print(json.dumps(result, indent=2))
    except (OSError, ValueError, KeyError, TypeError):
        p.error("Check catalog, page and simulation settings")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
