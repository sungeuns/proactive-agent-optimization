"""Public one-unit totals from two checked KRW CSV snapshots. No network or database."""

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path

HEADER = "shop,zone,revision,sku,unit,shipping,fee,stock,held"
LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
LIMIT = 65536
MAX = 999999999
LAST_MS = 253402300799999
ERROR = "원본 가격표, 구역, 판번호, 변경 목록과 유효 시간을 확인하세요. 불확실하면 최신 전체 자료를 다시 받으세요."


def need(ok):
    if not ok:
        raise ValueError(ERROR)


def unique(pairs):
    d = dict(pairs)
    need(len(d) == len(pairs))
    return d


def integer(n, low=0, high=MAX):
    need(type(n) is int and low <= n <= high)
    return n


def valid_line(line):
    need(type(line) is list and len(line) == 5)
    u, s, f, q, h = line
    integer(u, 1)
    for n in s, f:
        integer(n)
    integer(q, 0, 999999)
    integer(h, 0, q)
    need(u + s + f <= MAX)


def catalog(raw):
    need(type(raw) is bytes and len(raw) <= LIMIT)
    header, *lines = (
        raw.decode("utf-8-sig")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .removesuffix("\n")
        .split("\n")
    )
    need(header == HEADER and 1 <= len(lines) <= 128)
    scope = None
    items = {}
    labels = set()
    for line in lines:
        parts = line.split(",")
        need(len(parts) == 9)
        shop, zone, tag, k, *fields = parts
        need(
            LABEL.fullmatch(shop)
            and re.fullmatch("[0-9]{5}", zone)
            and re.fullmatch("r[1-9][0-9]{0,8}", tag)
        )
        here = (shop, zone, int(tag[1:]))
        need(scope is None or here == scope)
        scope = here
        need(LABEL.fullmatch(k) and k.lower() not in labels)
        labels.add(k.lower())
        need(all(re.fullmatch("0|[1-9][0-9]{0,8}", x) for x in fields))
        items[k] = list(map(int, fields))
        valid_line(items[k])
    return (*scope, items)


def pack(obj):
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def unpack(raw):
    need(type(raw) is bytes and len(raw) <= LIMIT)
    obj = json.loads(raw.decode(), object_pairs_hook=unique)
    need(type(obj) is dict)
    return obj


def render(data):
    shop, zone, r, items = data
    rows = [HEADER]
    for k in sorted(items):
        rows.append(",".join([shop, zone, f"r{r}", k, *map(str, items[k])]))
    return ("\n".join(rows) + "\n").encode()


def label(data):
    shop, zone, r, _ = data
    return {
        "shop": shop,
        "zone": zone,
        "revision": r,
        "digest": hashlib.sha256(render(data)).hexdigest(),
    }


def head(raw, issued, until):
    integer(issued, 1, LAST_MS)
    integer(until, issued + 1, LAST_MS)
    return pack({**label(catalog(raw)), "issued": issued, "until": until})


def changes(before, after):
    a, b = catalog(before), catalog(after)
    need(a[:2] == b[:2] and b[2] == a[2] + 1 and a[3].keys() == b[3].keys())
    diff = {k: v for k, v in b[3].items() if a[3][k] != v}
    return pack({"from": label(a), "to": label(b), "changes": diff})


def current(data, marker, now):
    h = unpack(marker)
    integer(now, 1, LAST_MS)
    issued = integer(h.get("issued"), 1, now)
    until = integer(h.get("until"), now + 1, LAST_MS)
    need(pack(h) == pack({**label(data), "issued": issued, "until": until}))
    return issued


def merge(before, update, marker, now):
    data = catalog(before)
    d = unpack(update)
    need(set(d) == {"from", "to", "changes"} and pack(d["from"]) == pack(label(data)))
    shop, zone, r, items = data
    diff = d["changes"]
    need(type(diff) is dict and diff.keys() <= items.keys())
    for k, v in diff.items():
        valid_line(v)
        need(v != items[k])
    result = (shop, zone, integer(r + 1), items | diff)
    need(pack(d["to"]) == pack(label(result)))
    current(result, marker, now)
    return render(result)


def project(raw, marker, now):
    data = catalog(raw)
    issued = current(data, marker, now)
    shop, zone, _, items = data
    offers = [
        {"sku": k, "price": u + s + f, "available": q > h}
        for k, (u, s, f, q, h) in sorted(items.items())
    ]
    return pack([{"shop": shop, "zone": zone, "at": issued, "items": offers}])


def read(file):
    with file.open("rb") as f:
        return f.read(LIMIT + 1)


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    actions = p.add_subparsers(dest="op", required=True)
    for name, files in (
        ("head", ["csv"]),
        ("diff", ["before", "after"]),
        ("apply", ["before", "update", "marker"]),
        ("watch", ["csv", "marker"]),
    ):
        arg = actions.add_parser(name, allow_abbrev=False)
        for f in files:
            arg.add_argument(f, type=Path)
        if name == "head":
            arg.add_argument("--issued-ms", type=int, required=True)
            arg.add_argument("--until-ms", type=int, required=True)
    a = p.parse_args()
    try:
        if a.op == "head":
            raw = head(read(a.csv), a.issued_ms, a.until_ms)
        elif a.op == "diff":
            raw = changes(read(a.before), read(a.after))
        elif a.op == "apply":
            raw = merge(
                read(a.before),
                read(a.update),
                read(a.marker),
                time.time_ns() // 1000000,
            )
        else:
            raw = project(read(a.csv), read(a.marker), time.time_ns() // 1000000)
        sys.stdout.buffer.write(raw)
    except (ValueError, TypeError, RecursionError, OSError):
        p.error(ERROR)


if __name__ == "__main__":
    main()
