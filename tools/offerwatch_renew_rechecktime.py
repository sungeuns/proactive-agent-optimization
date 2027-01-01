"""Seller-local quantity windows. A review time never grants availability."""

import argparse
import json
import re
from pathlib import Path

HEADER = "expires_ms,quantity"
DAY = 86400000
LIMIT = 65536
ERROR = "만료까지 남은 시간과 수량, 총재고, 확인 간격, 마감 및 검산 시간을 확인하세요."


def need(ok):
    if not ok:
        raise ValueError(ERROR)


def integer(n, low, high):
    need(type(n) is int and low <= n <= high)
    return n


def parse(raw):
    need(type(raw) is bytes and len(raw) <= LIMIT)
    text = (
        raw.decode("utf-8-sig")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .removesuffix("\n")
    )
    header, *lines = text.split("\n")
    need(header == HEADER and 1 <= len(lines) <= 128)
    result = []
    for line in lines:
        duration, amount = line.split(",")
        need(
            re.fullmatch("[1-9][0-9]{0,7}", duration)
            and re.fullmatch("[1-9][0-9]{0,3}", amount)
        )
        result.append((integer(int(duration), 1, DAY), integer(int(amount), 1, 9999)))
    return result


def evaluate(rows, stock, want, step, close, cost):
    integer(stock, 1, 9999)
    integer(want, 1, 9999)
    integer(step, 1, 60000)
    integer(close, 1, DAY)
    integer(cost, 0, 60000)
    need(type(rows) in (list, tuple) and 1 <= len(rows) <= 128)
    groups = {}
    for delay, count in rows:
        integer(delay, 1, DAY)
        integer(count, 1, 9999)
        groups[delay] = groups.get(delay, 0) + count
    available = stock - sum(groups.values())
    need(available >= 0)
    first = 0 if available >= want else min(groups)
    ready = 0 if available >= want else None
    for delay in sorted(groups):
        if ready is not None:
            break
        available += groups[delay]
        if available >= want:
            ready = delay
    review = None if ready is None else (ready + step - 1) // step * step
    finish = None if review is None else review + cost
    return {
        "first": first,
        "ready": ready,
        "review": review,
        "finish": finish,
        "timely": finish is not None and finish < close,
    }


def hint(rows, stock, want, step, close, cost, *, at):
    integer(at, 1, 253402300799999 - DAY)
    d = evaluate(rows, stock, want, step, close, cost)
    return {"reviewAt": at + d["review"] if d["timely"] else None}


def accept_hint(info, *, now, until, cost):
    """Return a due time only. A late wake can still afford a real check."""
    integer(now, 1, 253402300799999)
    integer(until, 1, 253402300799999)
    integer(cost, 0, 60000)
    need(type(info) is dict and set(info) == {"reviewAt"})
    at = info["reviewAt"]
    if at is None:
        return None
    at = integer(at, 1, 253402300799999)
    need(at <= now + DAY)
    review = max(at, now)
    return review if review + cost < until else None


def main():
    ap = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    ap.add_argument("csv", type=Path)
    for name in ("stock", "want", "step", "close", "cost"):
        ap.add_argument("--" + name, type=int, required=True)
    ap.add_argument(
        "--public-at",
        type=int,
        help="emit only reviewAt, relative to this Unix millisecond origin",
    )
    a = ap.parse_args()
    try:
        with a.csv.open("rb") as file:
            rows = parse(file.read(LIMIT + 1))
        args = (rows, a.stock, a.want, a.step, a.close, a.cost)
        result = evaluate(*args) if a.public_at is None else hint(*args, at=a.public_at)
        print(json.dumps(result, separators=(",", ":")))
    except (ValueError, TypeError, OSError, OverflowError):
        ap.error(ERROR)


if __name__ == "__main__":
    main()
