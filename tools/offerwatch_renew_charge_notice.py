"""Offline pilot for a versioned, single-item KRW fee. No external operations."""

import argparse
import json
import re
import sys
from pathlib import Path

FIELDS = ["sku", "zone", "quantity", "fee", "revision", "at"]
CARD = '<p data-revision="{revision}" data-at="{at}">상품 {sku} · 구역 {zone} · {quantity}개 포장료 {fee}원</p>'


def check(ok):
    if not ok:
        raise ValueError("판매자 요금 기록이 잘못됐습니다.")


def verify(x):
    check(type(x) is dict and set(x) == set(FIELDS))
    check(
        isinstance(x["sku"], str)
        and re.fullmatch("[A-Za-z0-9][A-Za-z0-9._-]{0,63}", x["sku"])
    )
    check(isinstance(x["zone"], str) and re.fullmatch("[0-9]{5}", x["zone"]))
    check(all(type(x[k]) is int for k in FIELDS[2:]))
    check(
        x["quantity"] == 1
        and 0 <= x["fee"] <= 999999999
        and 0 < x["revision"] <= 9007199254740991
        and 0 < x["at"] <= 253402300799999
    )


def encode(notice, fmt):
    check(fmt in ("html", "json"))
    verify(notice)
    if fmt == "html":
        return CARD.format(**notice).encode()
    return json.dumps(notice, sort_keys=True, separators=(",", ":")).encode()


def unique(pairs):
    obj = dict(pairs)
    check(len(obj) == len(pairs))
    return obj


def decode(raw, fmt, revision):
    check(fmt in ("html", "json") and type(raw) is bytes and 0 < len(raw) <= 4096)
    if fmt == "html":
        m = re.fullmatch(
            r'<p data-revision="([0-9]+)" data-at="([0-9]+)">상품 ([A-Za-z0-9._-]+) · 구역 ([0-9]{5}) · 1개 포장료 ([0-9]+)원</p>',
            raw.decode().strip(),
        )
        check(m)
        obj = {
            "sku": m[3],
            "zone": m[4],
            "quantity": 1,
            "fee": int(m[5]),
            "revision": int(m[1]),
            "at": int(m[2]),
        }
        check(encode(obj, fmt) == raw.strip())
    else:
        obj = json.loads(raw.decode(), object_pairs_hook=unique)
        verify(obj)
    if revision is not None:
        check(type(revision) is int and 0 < revision <= 9007199254740991)
        if obj["revision"] != revision:
            return None
    return obj


def apply_fee(row, fee):
    check(row["zone"] == fee["zone"] and fee["at"] <= row["at"])
    hits = [i for i, p in enumerate(row["items"]) if p["sku"] == fee["sku"]]
    check(len(hits) == 1)
    item = row["items"][hits[0]]
    check(type(item["price"]) is int and 1 <= item["price"] <= 999999999 - fee["fee"])
    item["price"] += fee["fee"]


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("catalog", type=Path)
    parser.add_argument("notice", type=Path)
    parser.add_argument("--format", required=True, choices=("html", "json"))
    parser.add_argument("--revision", type=int, required=True)
    args = parser.parse_args()
    try:
        with args.notice.open("rb") as f:
            fee = decode(f.read(4097), args.format, args.revision)
        with args.catalog.open("rb") as f:
            data = f.read(2097153)
        check(len(data) < 2097153)
        rows = json.loads(data.decode(), object_pairs_hook=unique)
        check(type(rows) is list and len(rows) == 1 and type(rows[0]) is dict)
        if fee is not None:
            apply_fee(rows[0], fee)
        else:
            print("요금 판번호 불일치. 원래 예상가로 검산합니다.", file=sys.stderr)
        print(json.dumps(rows, separators=(",", ":")))
    except (ValueError, KeyError, IndexError, TypeError, OSError, RecursionError):
        parser.error(
            "원본 가격표 한 장과 같은 판매자의 해당 상품·구역 단품 요금 기록이 필요합니다."
        )


if __name__ == "__main__":
    main()
