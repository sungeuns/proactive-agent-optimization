"""Canonical public RP-01 offer for a single synthetic shop, region and currency."""

import json
import re
from datetime import UTC, datetime, timedelta

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
MAX_MS = 253_402_300_799_999
FIELDS = ("revision", "applied_ms", "total_krw", "in_stock")
HEAD = (
    '<!doctype html><html lang="ko"><meta charset="utf-8"><title>Demo RP-01</title>'
    "<h1>Demo RP-01 · 배송지 63122</h1>"
)
QUOTE = "<p>{} {}차 · 적용 {} UTC · 배송 포함 {}원 · 재고 있음</p>"
END = "<p>마감 {} UTC</p></html>"
DATE = r"([0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3})"
NUM = r"([1-9][0-9]{0,8})"
PAGE = re.compile(
    re.escape(HEAD)
    + QUOTE.format("현재", NUM, DATE, NUM)
    + "(?:"
    + QUOTE.format("직전", NUM, DATE, NUM)
    + ")?"
    + END.format(DATE)
)


def _need(ok):
    if not ok:
        raise ValueError("Invalid public offer")


def _quote(row):
    _need(type(row) is list and len(row) == 4 and all(type(x) is int for x in row))
    seq, tick, total, stock = row
    _need(1 <= seq <= 999_999_999 and 1 <= tick <= MAX_MS)
    _need(1 <= total <= 999_999_999 and stock == 1)
    return dict(zip(FIELDS, row, strict=True))


def _utc(tick):
    return (
        (EPOCH + timedelta(milliseconds=tick))
        .isoformat(" ", timespec="milliseconds")
        .removesuffix("+00:00")
    )


def _tick(date):
    return (datetime.fromisoformat(date + "+00:00") - EPOCH) // timedelta(
        milliseconds=1
    )


def _paragraph(label, row):
    return QUOTE.format(label, row[0], _utc(row[1]), row[2])


def render(current: list, prior: list | None, end: int, fmt: str) -> bytes:
    now = _quote(current)
    before = None if prior is None else _quote(prior)
    _need(type(end) is int and current[1] < end <= MAX_MS)
    if prior is not None:
        _need(prior[0] == current[0] - 1 and prior[1] < current[1])
    if fmt == "html":
        body = HEAD + _paragraph("현재", current)
        if prior is not None:
            body += _paragraph("직전", prior)
        return (body + END.format(_utc(end))).encode()
    _need(fmt == "json")
    return json.dumps(
        {
            "shop": "Demo",
            "sku": "RP-01",
            "zone": "63122",
            "current": now,
            "prior": before,
            "until_ms": end,
        },
        separators=(",", ":"),
    ).encode()


def _row(obj):
    _need(type(obj) is dict)
    return [obj.get(k) for k in FIELDS]


def parse(raw: bytes, fmt: str) -> dict:
    """Accept only exact output of this publisher. The caller enforces freshness."""
    _need(type(raw) is bytes and 0 < len(raw) <= 1024)
    text = raw.decode("utf-8")
    if fmt == "html":
        match = PAGE.fullmatch(text)
        _need(match)
        current = [int(match[1]), _tick(match[2]), int(match[3]), 1]
        prior = [int(match[4]), _tick(match[5]), int(match[6]), 1] if match[4] else None
        end = _tick(match[7])
    else:
        _need(fmt == "json" and text.count("{") <= 3 and "[" not in text)
        obj = json.loads(text)
        _need(type(obj) is dict)
        current = _row(obj.get("current"))
        prior = None if obj.get("prior") is None else _row(obj["prior"])
        end = obj.get("until_ms")
    _need(render(current, prior, end, fmt) == raw)
    return {"record": current, "prior": prior, "end": end}
