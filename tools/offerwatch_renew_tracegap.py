"""Classify returning discounts with partial price and availability histories."""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

HEADER = "sku,revision,total,available"
LIMIT = 65536
MAX = 999999999
LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
ERROR = (
    "상품·판번호·금액·재고 또는 복원 자료의 범위를 확인하세요. 불확실하면 보류하세요."
)


def need(ok):
    if not ok:
        raise ValueError(ERROR)


def read(path):
    with path.open("rb") as file:
        data = file.read(LIMIT + 1)
    need(len(data) <= LIMIT)
    return data


def parse(raw):
    need(type(raw) is bytes and len(raw) <= LIMIT)
    text = (
        raw.decode("utf-8-sig")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .removesuffix("\n")
    )
    head, *rows = text.split("\n")
    need(head == HEADER and 2 <= len(rows) <= 4096)
    groups = {}
    for line in rows:
        sku, rev, value, stock = line.split(",")
        need(LABEL.fullmatch(sku) and re.fullmatch("r[1-9][0-9]?", rev))
        need(value == "" or re.fullmatch("[1-9][0-9]{0,8}", value))
        need(stock in ("", "0", "1"))
        i = int(rev[1:])
        entries = groups.setdefault(sku, {})
        need(i <= 64 and i not in entries)
        entries[i] = (int(value) if value else None, int(stock) if stock else None)
    need(1 <= len(groups) <= 64 and len({k.lower() for k in groups}) == len(groups))
    n = len(next(iter(groups.values())))
    need(2 <= n <= 64)
    out = {}
    for k, values in sorted(groups.items()):
        need(set(values) == set(range(1, n + 1)))
        need(values[1][0] is not None and values[1][1] == 1)
        out[k] = [values[i] for i in range(1, n + 1)]
    return out


def render(groups):
    lines = [HEADER]
    for k, v in sorted(groups.items()):
        lines.extend(
            f"{k},r{i},{cost or ''},{'' if ok is None else ok}"
            for i, (cost, ok) in enumerate(v, 1)
        )
    raw = ("\n".join(lines) + "\n").encode()
    need(len(raw) <= LIMIT)
    return raw


def bounds(history):
    """Highest definite and possible price on the current uninterrupted run."""
    low = high = 0
    for cost, stock in history[:-1]:
        if stock == 0:
            low = high = 0
            continue
        high = max(high, cost or MAX)
        low = max(low, cost or 0) if stock == 1 else 0
    return low, high


def question(history, skipped=()):
    """Resolve most recent uncertainty about availability before earlier totals."""
    if None in history[-1]:
        return len(history) if len(history) not in skipped else None
    price = None
    for i in range(len(history) - 1, 0, -1):
        cost, stock = history[i - 1]
        if stock == 0:
            break
        if i not in skipped:
            if stock is None:
                return i
            if cost is None and price is None:
                price = i
    return price


def decision(history, cap):
    need(type(cap) is int and 1 <= cap <= MAX)
    cost, stock = history[-1]
    if stock == 0 or cost is not None and cost > cap:
        return "no"
    if cost is None or stock is None:
        return "hold"
    low, high = bounds(history)
    if low > cap:
        return "yes"
    return "hold" if high > cap else "no"


def audit(groups, cap):
    results = []
    for k, h in sorted(groups.items()):
        status = decision(h, cap)
        results.append(
            {
                "sku": k,
                "status": status,
                "ask": question(h) if status == "hold" else None,
            }
        )
    return results


def public_gap(history):
    """Could a repair change the verdict at ANY cap? No watch values are needed."""
    price, stock = history[-1]
    if stock == 0:
        return False
    if price is None or stock is None:
        return True
    lo, hi = bounds(history)
    return hi > max(price, lo)


def plan(groups, skipped=None):
    """Request at most one observation per product in a public round."""
    blocked = skipped or {}
    return [
        (k, i)
        for k, h in sorted(groups.items())
        if public_gap(h) and (i := question(h, blocked.get(k, ()))) is not None
    ]


def merge(history, replacement):
    base, stock = history
    cost, available = replacement
    need(
        (base is None or cost is None or base == cost)
        and (stock is None or available is None or stock == available)
    )
    return (cost if base is None else base, available if stock is None else stock)


def recover(data, source, rounds=64):
    """Offline comparison against another export of exactly the same observations."""
    need(type(rounds) is int and 0 <= rounds <= 64 and source.keys() == data.keys())
    result = {k: h.copy() for k, h in data.items()}
    for k, h in data.items():
        for before, after in zip(h, source[k], strict=True):
            merge(before, after)
    asked = []
    skipped = {}
    for _ in range(rounds):
        requests = plan(result, skipped)
        if not requests:
            break
        asked.append(requests)
        for k, i in requests:
            result[k][i - 1] = merge(result[k][i - 1], source[k][i - 1])
            skipped.setdefault(k, set()).add(i)
    return result, asked


def tag(raw):
    return hashlib.sha256(raw).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = p.add_subparsers(dest="op", required=True)
    for op in ("check", "plan", "recover"):
        cmd = sub.add_parser(op, allow_abbrev=False)
        cmd.add_argument("csv", type=Path)
        if op == "check":
            cmd.add_argument("--cap", required=True, type=int)
        elif op == "recover":
            cmd.add_argument("archive", type=Path)
            cmd.add_argument("--rounds", type=int, default=64)
            cmd.add_argument("--report", action="store_true")
    a = p.parse_args()
    try:
        raw = read(a.csv)
        data = parse(raw)
        if a.op == "check":
            answer = audit(data, a.cap)
        elif a.op == "plan":
            answer = {"source": tag(raw), "rows": plan(data)}
        else:
            other = read(a.archive)
            result, asked = recover(data, parse(other), a.rounds)
            updated = render(result)
            if not a.report:
                sys.stdout.buffer.write(updated)
                return
            answer = {
                "source": tag(raw),
                "archive": tag(other),
                "result": tag(updated),
                "rounds": asked,
                "unresolved": [k for k, h in result.items() if public_gap(h)],
            }
        print(json.dumps(answer, separators=(",", ":"), allow_nan=False))
    except (TypeError, ValueError, OSError, OverflowError):
        p.error(ERROR)


if __name__ == "__main__":
    main()
