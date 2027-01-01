"""Local vendor publication receipts. A missing code says nothing about stock."""

import json
import re

CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}")
LIMIT = 256


def check(ok):
    if not ok:
        raise ValueError("Invalid or stale publication receipt")


def codes(items):
    check(type(items) in (list, tuple) and len(items) <= LIMIT)
    check(all(type(i) is str and CODE.fullmatch(i) for i in items))
    check(len(set(items)) == len(items))
    return sorted(items)


def encode(shop, slot, branches, *, approved=False, kind="json"):
    """Host supplies a pre-approved public scope, never a customer watchlist."""
    check(approved is True and type(shop) is str and CODE.fullmatch(shop))
    check(type(slot) is int and 0 <= slot < 2**53 and kind in ("json", "html"))
    items = codes(branches)
    if kind == "html":
        text = f"<p>{shop} 매장 {slot}회차 자료 공개 지점 · {', '.join(items) or '없음'}</p>"
    else:
        text = json.dumps(
            {"shop": shop, "slot": slot, "published": items}, separators=(",", ":")
        )
    raw = text.encode()
    check(len(raw) < 8192)
    return raw


def decode(raw, *, shop, slot, kind="json"):
    """Strict lab formats only. Compare against independently bound shop and slot."""
    check(type(raw) is bytes and 0 < len(raw) < 8192)
    if kind == "html":
        match = re.fullmatch(
            r"<p>\S+ 매장 [0-9]{1,16}회차 자료 공개 지점 · (.+)</p>", raw.decode()
        )
        check(match)
        items = [] if match[1] == "없음" else match[1].split(", ")
    else:
        try:
            doc = json.loads(raw.decode())
        except RecursionError as e:
            raise ValueError("Receipt too deep") from e
        check(type(doc) is dict)
        items = doc.get("published")
    check(encode(shop, slot, items, approved=True, kind=kind) == raw)
    return tuple(items)


def select(published, watching, used, remaining):
    """Local only. Reserve one detail request per distinct, still-permitted branch."""
    check(type(remaining) is int and 0 <= remaining <= LIMIT)
    active = set(codes(watching)) - set(codes(used))
    return [k for k in codes(published) if k in active][:remaining]
