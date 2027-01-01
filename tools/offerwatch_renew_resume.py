"""One public history for local discount and back-in-stock preferences. Offline pilot."""

import argparse
import hashlib
import json
import runpy
import sys
import time
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_gather_updates as u
else:
    u = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("updates.py"))))

MAX_BYTES = 2_097_152
FORMAT = "OfferWatch-Resume-1"
ERROR = "판번호, 상품, 선점 수량과 시각을 확인하세요. 누락된 가격표를 복원하기 전에는 판정을 보류하세요."
MODES = ("continuous", "skip")
need = u.need


def total(row):
    return sum(row[:3]) if row[3] > row[4] else None


def decode(raw):
    need(type(raw) is bytes and len(raw) <= MAX_BYTES)
    p = json.loads(raw.decode("utf8"), object_pairs_hook=u.unique)
    need(
        type(p) is dict
        and set(p)
        == {
            "format",
            "shop",
            "zone",
            "first",
            "revision",
            "issued",
            "until",
            "items",
            "breaks",
            "highs",
        }
        and p["format"] == FORMAT
    )
    first = u.integer(p["first"], 1)
    rev = u.integer(p["revision"], first)
    start = u.integer(p["issued"], 1, u.LAST_MS)
    u.integer(p["until"], start + 1, u.LAST_MS)
    items = p["items"]
    need(all(type(p[k]) is dict for k in ("items", "breaks", "highs")))
    need(
        1 <= len(items) <= 128
        and p["breaks"].keys() <= items.keys()
        and p["highs"].keys() <= items.keys()
    )
    need(type(p["shop"]) is str and type(p["zone"]) is str)
    for k, row in items.items():
        u.valid_line(row)
        last = total(row)
        wall = u.integer(p["breaks"][k], first, rev) if k in p["breaks"] else 0
        need((last is None) == (wall == rev))
        points = p["highs"].get(k, [])
        need(type(points) is list and (len(points) > 0 or k not in p["highs"]))
        index = rev
        floor = last or 0
        for point in reversed(points):
            need(type(point) is list and len(point) == 2)
            index = u.integer(point[0], first, index - 1)
            floor = u.integer(point[1], floor + 1)
            need(index != wall)
    data = (p["shop"], p["zone"], rev, items)
    need(u.catalog(u.render(data)) == data)
    return p


def publish(previous, csv, issued, until):
    """Advance by one sampled revision. Never infer a change across a missing input."""
    shop, zone, rev, items = u.catalog(csv)
    if previous is None:
        p = {
            "format": FORMAT,
            "shop": shop,
            "zone": zone,
            "first": rev,
            "highs": {},
            "breaks": {},
        }
    else:
        p = decode(previous)
        need((p["shop"], p["zone"], p["revision"] + 1) == (shop, zone, rev))
        need(p["items"].keys() == items.keys() and p["issued"] < issued)
    for k, row in items.items():
        points = p["highs"].get(k, [])
        if previous is not None:
            old = total(p["items"][k])
            if old is not None:
                points.append([rev - 1, old])
        price = total(row)
        if price is None:
            p["breaks"][k] = rev
        else:
            while points and points[-1][1] <= price:
                points.pop()
        if points:
            p["highs"][k] = points
        else:
            p["highs"].pop(k, None)
    p.update(revision=rev, issued=issued, until=until, items=items)
    raw = u.pack(p)
    decode(raw)
    return raw


def marker(raw):
    p = decode(raw)
    return u.pack(
        {
            **{
                k: p[k]
                for k in ("shop", "zone", "first", "revision", "issued", "until")
            },
            "digest": hashlib.sha256(raw).hexdigest(),
        }
    )


def fresh(raw, head, now):
    p = decode(raw)
    need(
        marker(raw) == u.pack(u.unpack(head))
        and p["issued"] <= u.integer(now, 1, u.LAST_MS) < p["until"]
    )
    return p


def witness(p, sku, joined, cap, mode):
    """Return latest qualifying observation, including the accepted enrollment row."""
    need(type(sku) is str and sku in p["items"] and mode in MODES)
    u.integer(joined, p["first"], p["revision"])
    u.integer(cap, 1)
    current = total(p["items"][sku])
    if current is None or current > cap:
        return None
    after = joined if mode == "skip" else max(joined, p["breaks"].get(sku, 0) + 1)
    for index, amount in reversed(p["highs"].get(sku, [])):
        if index < after:
            break
        if amount > cap:
            return index
    return None


def timeline(raw):
    need(type(raw) is bytes and len(raw) <= u.LIMIT)
    text = (
        raw.decode("utf-8-sig")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .removesuffix("\n")
    )
    header, *lines = text.split("\n")
    need(header == u.HEADER and 2 <= len(lines) <= 64)
    out = []
    key = None
    for i, line in enumerate(lines, 1):
        raw = (header + "\n" + line + "\n").encode()
        shop, zone, rev, items = u.catalog(raw)
        (k,) = items
        if key is None:
            key = (shop, zone, k)
        need(key == (shop, zone, k) and rev == i)
        out.append(raw)
    return out


def compare(raw, joined, cap):
    path = timeline(raw)
    packet = None
    last = None
    for i, source in enumerate(path, 1):
        packet = publish(packet, source, i, i + 1)
        if i == joined or i == len(path) - 1:
            (v,) = u.catalog(source)[3].values()
            last = total(v)
            if i == joined:
                need(last is not None)
    p = decode(packet)
    (k,) = p["items"]
    u.integer(joined, 1, len(path) - 1)
    w = witness(p, k, joined, cap, "continuous")
    current = total(p["items"][k])
    now = current is not None and current <= cap
    return {
        "now": now,
        "previous": now and last is not None and last > cap,
        "skip": witness(p, k, joined, cap, "skip") is not None,
        "continuous": w is not None,
        "witness": w,
    }


def read(path):
    with path.open("rb") as file:
        return file.read(MAX_BYTES + 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    actions = parser.add_subparsers(dest="op", required=True)
    add = actions.add_parser("publish", allow_abbrev=False)
    add.add_argument("csv", type=Path)
    add.add_argument("--previous", type=Path)
    add.add_argument("--issued-ms", type=int, required=True)
    add.add_argument("--until-ms", type=int, required=True)
    actions.add_parser("head").add_argument("packet", type=Path)
    check = actions.add_parser("verify", allow_abbrev=False)
    check.add_argument("packet", type=Path)
    check.add_argument("head", type=Path)
    replay = actions.add_parser("compare", allow_abbrev=False)
    replay.add_argument("csv", type=Path)
    replay.add_argument("--join", type=int, required=True)
    replay.add_argument("--cap", type=int, required=True)
    a = parser.parse_args()
    try:
        if a.op == "publish":
            out = publish(
                read(a.previous) if a.previous else None,
                u.read(a.csv),
                a.issued_ms,
                a.until_ms,
            )
        elif a.op == "head":
            out = marker(read(a.packet))
        elif a.op == "verify":
            p = fresh(read(a.packet), u.read(a.head), time.time_ns() // 1000000)
            out = u.pack({"revision": p["revision"], "count": len(p["items"])})
        else:
            out = u.pack(compare(u.read(a.csv), a.join, a.cap))
        sys.stdout.buffer.write(out)
    except (ValueError, TypeError, OSError, RecursionError, OverflowError):
        parser.error(ERROR)


if __name__ == "__main__":
    main()
