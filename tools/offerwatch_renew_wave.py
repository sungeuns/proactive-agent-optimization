"""Offline reconciliation of a single seller's public one-item prices with fresh carts."""

import argparse
import json
import re
import sys
from pathlib import Path

HEADER = "sku,unit,shipping,fee,stock,held,available,total"
EXAMPLE = (
    HEADER
    + """
OW-A,95000,4000,0,2,0,1,99000
OW-B,95000,4000,0,1,0,1,99001
OW-C,96000,4000,0,1,0,0,
OW-D,96000,4000,0,1,1,0,
"""
)
LIMIT = 65536
MAX = 999999999
LABEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}")


def need(condition):
    if not condition:
        raise ValueError("같은 시점의 단품 기록, 열과 정수 형식을 확인하세요.")


def lines(raw, header):
    need(type(raw) is bytes and len(raw) <= LIMIT)
    text = (
        raw.decode("utf-8-sig")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .removesuffix("\n")
    )
    rows = [
        [
            field[1:-1]
            if len(field) >= 2 and field.startswith('"') and field.endswith('"')
            else field
            for field in line.split(",")
        ]
        for line in text.split("\n")
    ]
    fields = header.split(",")
    need(
        5 <= len(rows) <= 129
        and rows[0] == fields
        and all(len(r) == len(fields) for r in rows)
    )
    return rows[1:]


def number(value, lower=0, upper=MAX):
    need(re.fullmatch("0|[1-9][0-9]{0,8}", value))
    n = int(value)
    need(lower <= n <= upper)
    return n


def audit(raw):
    prices = stock_errors = 0
    seen = set()
    examples = []
    for sku, u, s, f, q, h, a, t in lines(raw, HEADER):
        need(LABEL.fullmatch(sku) and sku.lower() not in seen)
        seen.add(sku.lower())
        cost = number(u, 1) + number(s) + number(f)
        stock = number(q, 0, 999999)
        held = number(h, 0, stock)
        yes = number(a, 0, 1)
        need(cost <= MAX and (yes or t == ""))
        total = number(t, 1) if yes else None
        if (stock > held) != bool(yes):
            stock_errors += 1
        elif yes and cost != total:
            prices += 1
        else:
            continue
        if len(examples) < 5:
            examples.append(sku)
    return {
        "count": len(seen),
        "stockErrors": stock_errors,
        "priceErrors": prices,
        "match": len(seen) - prices - stock_errors,
        "blocked": bool(examples),
        "examples": examples,
    }


def combine(public, carts):
    """Join only matching scope, revision and product keys in a pre-sanitized pair."""
    prefix = "shop,zone,revision,sku,"
    offers = lines(public, prefix + "unit,shipping,fee,stock,held")
    actual = lines(carts, prefix + "available,total")
    shop, zone, revision = offers[0][:3]
    need(
        LABEL.fullmatch(shop)
        and re.fullmatch("[0-9]{5}", zone)
        and LABEL.fullmatch(revision)
    )
    need(all(row[:3] == offers[0][:3] for row in offers + actual))
    lookup = {r[3]: r[4:] for r in actual}
    need(
        len(lookup) == len(actual) == len(offers)
        and set(lookup) == {r[3] for r in offers}
    )
    output = (
        HEADER
        + "\n"
        + "".join(",".join(row[3:] + lookup[row[3]]) + "\n" for row in offers)
    )
    raw = output.encode()
    audit(raw)
    return raw


def read(p):
    with p.open("rb") as f:
        return f.read(LIMIT + 1)


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("csv", nargs="?", type=Path)
    p.add_argument("--join", type=Path, nargs=2, metavar=("PUBLIC", "CARTS"))
    p.add_argument("--example", action="store_true")
    p.add_argument(
        "--gate",
        action="store_true",
        help="Report counts only and exit 3 on any mismatch.",
    )
    a = p.parse_args()
    if sum(map(bool, (a.csv, a.join, a.example))) != 1 or (a.gate and a.example):
        p.error("CSV 한 장 또는 --join의 파일 두 장을 선택하세요.")
    try:
        if a.example:
            sys.stdout.buffer.write(EXAMPLE.encode())
            return
        raw = combine(*map(read, a.join)) if a.join else read(a.csv)
        if a.join and not a.gate:
            sys.stdout.buffer.write(raw)
            return
        result = audit(raw)
        if a.gate:
            del result["examples"]
        print(json.dumps(result, separators=(",", ":")))
        if a.gate and result["blocked"]:
            sys.exit(3)
    except (ValueError, OSError):
        p.error("파일 형식 또는 매장·구역·판번호·상품 집합이 맞지 않습니다.")


if __name__ == "__main__":
    main()
