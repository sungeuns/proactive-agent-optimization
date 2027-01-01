"""Filter a full public price list locally. Treat results only as leads for fresh cart checks."""

import argparse
import json
import re
import time
from pathlib import Path

PAGE = (
    '<!doctype html><html lang="ko"><meta charset="utf-8">'
    "<title>OfferWatch 배송 포함 예상액 확인용 가격표</title><pre>"
)
HEADER = "번호\tSKU\t상품가\t배송비\t확인기한(Unix초)"
MAX = 65536


def require(condition):
    if not condition:
        raise ValueError("Unverified file, grant, origin or time")


def distinct(pairs):
    require(len(pairs) == len(dict(pairs)))
    return dict(pairs)


def integer(n, minimum=1):
    return type(n) is int and minimum <= n < 10**12


def identities(rows, n):
    require(type(rows) is list and 1 <= len(rows) <= 100)
    seen = set()
    codes = set()
    for row in rows:
        require(type(row) is list and len(row) == n)
        i, code = row[:2]
        require(integer(i) and i not in seen)
        require(
            type(code) is str
            and code != "0"
            and re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9._-]{0,47}", code)
        )
        require(code.lower() not in codes)
        seen.add(i)
        codes.add(code.lower())


def unpack(raw):
    require(type(raw) is bytes and len(raw) <= MAX)
    text = raw.decode("utf-8")
    if text.startswith(PAGE):
        tail = "</pre></html>\n"
        require(text.endswith(tail))
        intro, header, *lines = text[len(PAGE) : -len(tail)].split("\n")
        match = re.fullmatch(
            r"한국 비회원 1개, 쿠폰 없음 · 원 · (https://[a-z.0-9-]+) · 확인 ([0-9]{10})",
            intro,
        )
        require(match and header == HEADER)
        rows = []
        for line in lines:
            cols = line.split("\t")
            require(len(cols) == 5)
            require(
                all(
                    re.fullmatch("0|[1-9][0-9]{0,11}", v)
                    for j, v in enumerate(cols)
                    if j != 1
                )
            )
            rows.append([int(v) if j != 1 else v for j, v in enumerate(cols)])
        return {
            "format": "offerwatch-kr-1",
            "origin": match[1],
            "read": int(match[2]),
            "rows": rows,
        }
    return json.loads(text, object_pairs_hook=distinct)


def select(raw, grant, now):
    """Use an independently supplied, still-active allowlist on the user's device."""
    require(type(grant) is dict and set(grant) == {"origin", "until", "watch"})
    root = grant["origin"]
    require(
        type(root) is str
        and len(root) <= 250
        and re.fullmatch(
            r"https://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", root
        )
    )
    require(integer(now) and integer(grant["until"]) and now < grant["until"])
    identities(grant["watch"], 3)
    approved = {}
    for i, sku, cap in grant["watch"]:
        require(integer(cap))
        approved[i] = (sku, cap)
    doc = unpack(raw)
    require(type(doc) is dict and set(doc) == {"format", "origin", "read", "rows"})
    require(doc["format"] == "offerwatch-kr-1" and doc["origin"] == root)
    at = doc["read"]
    require(integer(at) and 0 <= now - at < 900)
    identities(doc["rows"], 5)
    results = []
    seen = set()
    for i, sku, unit, shipping, end in doc["rows"]:
        require(integer(unit) and integer(shipping, 0) and unit + shipping <= 10**12)
        require(integer(end) and now < end <= at + 900)
        if i not in approved:
            continue
        name, limit = approved[i]
        require(name == sku)
        seen.add(i)
        if unit + shipping <= limit:
            results.append([i, sku, unit, shipping, min(end, grant["until"])])
    return {"needs_cart": sorted(results), "missing": sorted(set(approved) - seen)}


def load(path):
    require(path.is_file())
    with path.open("rb") as f:
        data = f.read(MAX + 1)
    require(len(data) <= MAX)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("page", type=Path)
    parser.add_argument("grant", type=Path)
    args = parser.parse_args()
    try:
        raw = load(args.page)
        grant = json.loads(load(args.grant).decode(), object_pairs_hook=distinct)
        print(json.dumps(select(raw, grant, int(time.time())), separators=(",", ":")))
    except (ValueError, OSError, RecursionError):
        parser.exit(
            2, "Unverified or expired input. Recheck the store and local permission.\n"
        )


if __name__ == "__main__":
    main()
