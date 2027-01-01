"""Offline first-day observations. These files are inputs, not proof of provenance."""

import json
import re

from tools import offerwatch_renew_usual as week

need = week.need
DAY = 86400000
HEADER = "shop,sku,zone,day,total_krw"
WATCH = "shop,sku,zone,cap_krw,min_drop_krw"
CART = "shop,sku,zone,revision,checked_ms,total_krw,available"
NAME = r"[A-Za-z0-9][A-Za-z0-9._-]{0,47}"
HTML = "<p>판매자 {} 상품 {} 배송지 {} 판 {} 확인 {} 종료 {} 재고 {} 배송포함 {}원 전날 {}원 지난7일 세번째 {}원</p>"
PATTERN = re.compile(
    HTML.format(f"({NAME})", f"({NAME})", r"([0-9]{5})", *([r"([0-9]{1,15})"] * 7))
)
FIELDS = [
    "shop",
    "sku",
    "zone",
    "revision",
    "observed_ms",
    "until_ms",
    "available",
    "total_krw",
    "previous_krw",
    "third_krw",
]


def scope(key):
    need(type(key) is list and len(key) == 3 and all(type(v) is str for v in key))
    need(
        all(re.fullmatch(NAME, v) for v in key[:2]) and re.fullmatch("[0-9]{5}", key[2])
    )


def num(v):
    need(type(v) is int and 0 < v < 10**15)
    return v


def number(s):
    need(
        type(s) is str
        and 0 < len(s) <= 15
        and s.isascii()
        and s.isdigit()
        and s == str(int(s))
    )
    return int(s)


def data(raw, header):
    need(type(raw) is bytes and 0 < len(raw) <= 4096)
    first, *rows = (
        raw.decode("utf-8-sig").replace("\r\n", "\n").removesuffix("\n").split("\n")
    )
    need(first == header)
    fields = [s.split(",") for s in rows]
    need(fields and all(len(row) == len(header.split(",")) for row in fields))
    key = fields[0][:3]
    scope(key)
    need(all(row[:3] == key for row in fields))
    return key, [row[3:] for row in fields]


def parse(raw, *, seller):
    key, rows = data(raw, HEADER)
    need(type(seller) is bool and len(rows) == 7 + int(seller))
    values = []
    for i, (day, cash) in enumerate(rows, -7):
        need(day == str(i))
        v = None if not seller and not cash else number(cash)
        need(v is None or week.amount(v))
        values.append(v)
    return key, values


def watch(raw):
    key, ((a, b),) = data(raw, WATCH)
    cap, minimum = number(a), number(b)
    need(week.amount(cap) and week.amount(minimum))
    return key, cap, minimum


def cart(raw):
    key, ((rev, at, cash, stock),) = data(raw, CART)
    values = [number(v) for v in (rev, at, cash, stock)]
    need(
        num(values[0])
        and num(values[1])
        and week.amount(values[2])
        and values[3] in (0, 1)
    )
    return key + values


def public(key, prices, rev, at, until, stock=1):
    scope(key)
    need(
        type(prices) is list
        and len(prices) == 8
        and all(week.amount(v) for v in prices)
    )
    return [*key, rev, at, until, stock, prices[-1], prices[-2], sorted(prices[:-1])[2]]


def encode(row, fmt):
    need(type(row) is list and len(row) == 10)
    scope(row[:3])
    rev, at, until, stock, now, yesterday, third = row[3:]
    need(num(rev) and num(at) < num(until) and type(stock) is int and stock in (0, 1))
    need(all(week.amount(x) for x in (now, yesterday, third)))
    if fmt == "html":
        return HTML.format(*row).encode()
    need(fmt == "json")
    return json.dumps(
        dict(zip(FIELDS, row, strict=True)), separators=(",", ":")
    ).encode()


def decode(raw):
    need(type(raw) is bytes and 0 < len(raw) <= 4096)
    if raw.startswith(b"<"):
        fmt = "html"
        match = PATTERN.fullmatch(raw.decode())
        need(match)
        parts = match.groups()
        row = [*parts[:3], *map(int, parts[3:])]
    else:
        fmt = "json"
        obj = json.loads(raw)
        need(type(obj) is dict and list(obj) == FIELDS)
        row = list(obj.values())
    need(raw == encode(row, fmt))
    return row


def history(key, values, day, *, compact):
    scope(key)
    num(day)
    week.valid(values)
    need(type(compact) is bool)
    name = "bounds" if compact else "week"
    values = [values[-1], *week.bounds(values)] if compact else values
    return archive_bytes([key, day, name, values])


def archive_bytes(record):
    need(type(record) is list and len(record) == 4)
    key, day, kind, values = record
    scope(key)
    num(day)
    if kind == "week":
        week.valid(values)
    else:
        need(kind == "bounds" and type(values) is list and len(values) == 3)
        prev, lo, hi = values
        need(prev is None or week.amount(prev))
        need(week.amount(lo) and week.amount(hi) and lo <= hi)
    return json.dumps(record, separators=(",", ":")).encode()


def archive(raw):
    need(type(raw) is bytes and 0 < len(raw) <= 4096)
    result = json.loads(raw)
    need(raw == archive_bytes(result))
    return result


def reference(record):
    _, _, kind, values = record
    if kind == "bounds":
        return values
    return [values[-1], *week.bounds(values)]


def compare(sale, records, key, cap, minimum, *, consent, final=None):
    """Both sources must support the private rule. Compare an independent cart last."""
    encode(sale, "json")
    archive_bytes(records)
    scope(key)
    need(week.amount(cap) and week.amount(minimum))
    if consent is not True:
        return "revoked"
    if sale[:3] != key or records[0] != key:
        return "scope"
    if sale[4] // DAY != records[1]:
        return "period"
    now, yesterday, third = sale[-3:]
    if not sale[6] or (final is not None and (not week.amount(final) or final != now)):
        return "cart"
    if not now <= cap < yesterday or third < now + minimum:
        return "skip"
    prev, lo, hi = reference(records)
    if prev is None:
        return "hold"
    if prev != yesterday or hi < now + minimum:
        return "conflict"
    return "candidate" if lo >= now + minimum else "hold"


def exercise(seller, observer, cap, minimum, final, consent):
    key, values = parse(seller, seller=True)
    other, old = parse(observer, seller=False)
    sale = public(key, values, 1, DAY, DAY + 1000)
    need(week.amount(final))
    return compare(
        sale,
        archive(history(other, old, 1, compact=False)),
        key,
        cap,
        minimum,
        consent=consent,
        final=final,
    )
