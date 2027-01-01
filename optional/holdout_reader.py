"""Offline, deterministic reference reader for a single SKU's sale page."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser

_NUMBER = r"(?:[1-9][0-9]{0,2}(?:,[0-9]{3})+|[1-9][0-9]*)"
_AMOUNT = re.compile(
    rf"(?<![A-Za-z0-9.,+-])(?:KRW|[₩￦])\s*({_NUMBER})(?![0-9.,])"
    rf"|(?<![0-9.,+-])({_NUMBER})\s*(?:원|KRW\b)",
    re.IGNORECASE,
)
_STAMP = re.compile(
    r"(?<!\d)([0-9]{4})\s*[-./년]\s*([0-9]{1,2})\s*[-./월]\s*([0-9]{1,2})"
    r"(?:일|[.])?(?:T|\s+)([0-9]{1,2}):([0-9]{2}):([0-9]{2})(?:\.0+)?"
    r"\s*[(]?\s*((?:UTC|GMT)?[+-][0-9]{2}:?[0-9]{2}|KST|UTC|GMT|Z|한국시간|한국 표준시)"
    r"(?![a-z0-9:+-])",
    re.IGNORECASE,
)
_ISO = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.0+)?(?:Z|[+-][0-9]{2}:[0-9]{2})"
)


def _seconds(match: re.Match[str]) -> int:
    zone = match[7].upper()
    if zone in ("KST", "한국시간", "한국 표준시"):
        offset = timedelta(hours=9)
    elif zone in ("UTC", "GMT", "Z"):
        offset = timedelta()
    else:
        zone = zone.removeprefix("UTC").removeprefix("GMT").replace(":", "")
        if int(zone[3:]) >= 60:
            raise ValueError("invalid offset")
        offset = timedelta(hours=int(zone[1:3]), minutes=int(zone[3:]))
        if zone[0] == "-":
            offset = -offset
    return int(datetime(*map(int, match.groups()[:6]), tzinfo=timezone(offset)).timestamp())


def _iso_seconds(value: str) -> int:
    if not isinstance(value, str) or not _ISO.fullmatch(value):
        raise ValueError("expected a complete, zoned timestamp")
    match = _STAMP.fullmatch(value)
    if not match:
        raise ValueError("invalid timestamp")
    return _seconds(match)


_BLOCK = set("article aside br dd div dl dt h1 h2 h3 h4 h5 h6 hr li main p section tr ul".split())  # noqa: SIM905 - preserve the frozen reader
_VOID = set("area base br col embed hr img input link meta param source track wbr".split())  # noqa: SIM905 - preserve the frozen reader
_SKIP = set("script style title template noscript svg del s strike nav footer".split())  # noqa: SIM905 - preserve the frozen reader
_HIDDEN = re.compile(r"(?:display\s*:\s*none|visibility\s*:\s*hidden)", re.IGNORECASE)


@dataclass
class _Row:
    text: str = ""
    hints: set[str] = field(default_factory=set)
    dates: list[tuple[int, str, str]] = field(default_factory=list)


class _Page(HTMLParser):
    def __init__(self, html: str):
        super().__init__()
        self.rows = [_Row()]
        self.scripts: list[str] = []
        self.prices: list[str] = []
        self.currencies: set[str] = set()
        self.stack: list[tuple[str, bool, str]] = []
        self.collect = False
        self.feed(html)
        self.close()

    def _break(self):
        if self.rows[-1].text.strip() or self.rows[-1].dates:
            self.rows.append(_Row())

    def handle_starttag(self, tag, attrs):
        a = {key: value or "" for key, value in attrs}
        if (
            tag == "script"
            and a.get("type", "").split(";")[0].strip().lower() == "application/ld+json"
        ):
            self.collect = True
            self.scripts.append("")
        hidden = bool(
            (self.stack and self.stack[-1][1])
            or tag in _SKIP
            or "hidden" in a
            or a.get("aria-hidden") == "true"
            or _HIDDEN.search(a.get("style", ""))
        )
        hint = " ".join(
            a.get(key, "") for key in ("class", "id", "itemprop", "aria-label", "data-testid")
        ).strip()
        if tag not in _VOID:
            self.stack.append((tag, hidden, hint))
        if hidden:
            return
        if tag in _BLOCK:
            self._break()
        prop = a.get("itemprop")
        value = a.get("content", a.get("value", ""))
        if prop == "price" and value:
            self.prices.append(value)
        elif prop == "priceCurrency" and value:
            self.currencies.add(value)
        stamp = a.get("datetime") if tag == "time" else value if prop == "validThrough" else ""
        if stamp:
            row = self.rows[-1]
            scope = " ".join([key for _, _, key in self.stack] + [hint])
            row.dates.append((len(row.text), stamp.strip(), scope))

    def handle_endtag(self, tag):
        if tag == "script":
            self.collect = False
        if tag in _VOID:
            return
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break
        if tag in _BLOCK:
            self._break()

    def handle_data(self, data):
        if self.collect:
            self.scripts[-1] += data
        elif data.strip() and not (self.stack and self.stack[-1][1]):
            row = self.rows[-1]
            row.text += " " + data.strip()
            row.hints.update(hint for _, _, hint in self.stack if hint)


def _schema(value, name):
    return any(
        t in (name, "https://schema.org/" + name, "http://schema.org/" + name)
        for t in (value if isinstance(value, list) else [value])
    )


def _products(obj):
    if isinstance(obj, list):
        for item in obj:
            yield from _products(item)
    elif isinstance(obj, dict):
        if _schema(obj.get("@type"), "Product"):
            yield obj
        for child in obj.values():
            yield from _products(child)


def _offer(product):
    offer = product.get("offers")
    if isinstance(offer, list) and len(offer) == 1:
        offer = offer[0]
    if not isinstance(offer, dict) or not _schema(offer.get("@type"), "Offer"):
        return None
    if offer.get("priceCurrency") != "KRW" or not _schema(offer.get("availability"), "InStock"):
        return None
    price = str(offer.get("price"))
    if not re.fullmatch(r"[1-9][0-9]*(?:\.0+)?", price):
        return None
    return int(price.split(".")[0]), _iso_seconds(offer.get("validThrough"))


_PRICE = re.compile(
    r"판매가|판매\s*가격|할인가|할인\s*가격|현재가|특가|세일가|행사가|최종가|즉시구매가"
    r"|(?:current|sale|selling|deal|final|discounted|offer|now)[ _-]*price|now\b|our price",
    re.IGNORECASE,
)
_OTHER_PRICE = re.compile(
    r"정상가|정가|원가|소비자가|기존가|배송|적립|쿠폰|할인액|절약|수수료|최소\s*주문"
    r"|shipping|delivery|coupon|\bsave\b|points|\bfee\b|\bwas\b|list[ _-]*price|regular|original|old[ _-]*price|msrp",
    re.IGNORECASE,
)
_END = re.compile(
    r"마감|종료|만료|기한|까지|남은\s*시간|(?<![a-z])ends?\b|(?:sale|offer|deal|promo)ends?\b|ending|expires?|expiry|expiration|deadline"
    r"|until|valid[ _-]*(?:through|to)|end[ _-]*(?:date|time|at)|cutoff|closes?",
    re.IGNORECASE,
)
_OTHER_DATE = re.compile(
    r"시작|게시|등록|수정|발송|배송|업데이트|출시|작성|오픈|쿠폰|start|publish|posted|updated?"
    r"|modified|shipping|delivery|coupon|valid[ _-]*from",
    re.IGNORECASE,
)
_UNRELATED = re.compile(
    r"(?:coupon|shipping|delivery|dispatch|returns?|쿠폰|배송|발송|반품)"
    r"(?:[ _-]*(?:use|order|사용|신청|주문|접수|유효))?[ _-]*"
    r"(?:ends?|expires?|expiry|deadline|cutoff|valid|마감|기한|종료|만료|기간)",
    re.IGNORECASE,
)


def _score(label, hints, primary, other):
    if primary is _END and (_UNRELATED.search(label) or _UNRELATED.search(hints)):
        return -1
    labels = [
        (m.start(), score)
        for pattern, score in ((primary, 2), (other, -1))
        for m in pattern.finditer(label)
    ]
    if labels:
        return max(labels)[1]
    if other.search(hints):
        return -1
    return 1 if primary.search(hints) else 0


def _best(candidates, minimum):
    rank = max((score for score, _ in candidates), default=-1)
    best = {value for score, value in candidates if score == rank}
    return best.pop() if rank >= minimum and len(best) == 1 else None


def _visible(page, sku):
    text = "\n".join(row.text for row in page.rows)
    if not re.search(r"(?<![A-Za-z0-9_-])" + re.escape(sku) + r"(?![A-Za-z0-9_-])", text):
        return None
    prices, dates = [], []
    if page.currencies == {"KRW"}:
        for value in page.prices:
            if re.fullmatch(_NUMBER + r"(?:\.0+)?", value):
                prices.append((1, int(value.replace(",", "").split(".")[0])))
    previous = ""
    for row in page.rows:
        line = " ".join(row.text.split())
        hints = " ".join(sorted(row.hints))
        start = 0
        for amount in _AMOUNT.finditer(line):
            label = line[start : amount.start()].strip() or (previous if not start else "")
            score = _score(label, hints, _PRICE, _OTHER_PRICE)
            value = int((amount[1] or amount[2]).replace(",", ""))
            prices.append((score, value))
            start = amount.end()
        cursor = 0
        for stamp in _STAMP.finditer(line):
            label = line[cursor : stamp.start()].strip() or (previous if not cursor else "")
            if re.match(r"\s*(?:까지|마감|종료|만료)", line[stamp.end() :]):
                label += " 까지"
            score = _score(label, hints, _END, _OTHER_DATE)
            if score >= 0:
                dates.append((score, _seconds(stamp)))
            cursor = stamp.end()
        position = 0
        for offset, dt, scope in row.dates:
            label = row.text[position:offset].strip()
            position = offset
            score = _score(label, scope, _END, _OTHER_DATE)
            if score == 0:
                score = _score(previous, scope, _END, _OTHER_DATE)
            if score == 0 and len(row.dates) == 1:
                score = _score(line, hints, _END, _OTHER_DATE)
            match = _STAMP.fullmatch(dt)
            if match and score >= 0:
                dates.append((score, _seconds(match)))
        previous = line if not (start or cursor or row.dates) else ""
    price, end = _best(prices, 0), _best(dates, 1)
    return (price, end) if price and end is not None else None


def read(html: str, sku: str) -> tuple[int, int] | None:
    """Read one unambiguous offer. Explicit structured product data takes priority."""
    if not sku.strip():
        return None
    try:
        page = _Page(html)
        products = [p for script in page.scripts for p in _products(json.loads(script))]
        if products:
            matches = [p for p in products if p.get("sku") == sku]
            return _offer(matches[0]) if len(matches) == 1 else None
        return _visible(page, sku)
    except (ValueError, RecursionError, OverflowError):
        return None


def read_control(html: str, sku: str) -> tuple[int, int] | None:
    """Strict visible one-line control, without semantic parsing."""
    if not sku.strip():
        return None
    pattern = re.compile(r"SKU " + re.escape(sku) + r" \| KRW ([1-9][0-9]*) \| Ends (\S+)")
    try:
        matches = {
            (int(m[1]), _iso_seconds(m[2]))
            for row in _Page(html).rows
            for line in row.text.splitlines()
            if (m := pattern.fullmatch(line.strip()))
        }
        return matches.pop() if len(matches) == 1 else None
    except (ValueError, RecursionError, OverflowError):
        return None
