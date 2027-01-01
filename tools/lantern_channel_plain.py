"""Korean plain-copy comparator for a previously authorized merchant fragment.

Uses visible product associations, strikeout, corrections and layout. Only a
candidate is returned. The caller must check the clock, consent and fresh cart.
"""

import re
from xml.etree import ElementTree as ET

from . import lantern_bulletin as b
from .lantern_bulletin_agent import fragment

_ITEM = re.compile(r"(?<![A-Za-z0-9_-])" + b.SKU.pattern + r"(?![A-Za-z0-9_-])")
_INACTIVE = re.compile(
    r"지난|예전|종료된|끝난|만료된|이미\s*(?:종료|만료)|(?:만료|종료)(?:되었|됐|됨|[.!]?$)|"
    r"(?:이전|옛|기존|종전)\s*(?:쿠폰|코드|번호)|취소된|폐기|"
    r"(?:사용|적용)(?:이|은|할|하실)?\s*(?:종료|불가|불능|금지|중지|제외|수\s*없|안\s*됨|되지\s*않|하지\s*마)|"
    r"다른\s*(상품|품목)|별도\s*쿠폰|헷갈리|[?？]"
)
_CURRENT = re.compile(
    r"신규|새(?:로|\s*(?:쿠폰|번호|코드|할인))|지금|현재|"
    r"(?:입력|사용|적용|복사)(?:해\s*주세요|하세요)"
)
_REPLACED = re.compile(
    r"^\s*(?:[은는이가을를]\s*)?(?:말고|대신|아니라|아닌|아닙니다|제외|→)"
)
_BREAK = re.compile(
    r"(?<=[.!?。？！])|[;|]|,\s+|(?<=말고)|(?<=대신)|(?<=아니라)|(?<=아닌)|(?<=→)"
)


def _text(node):
    return " ".join(" ".join(node.itertext()).split())


def _tables(root, sku):
    """Pair a column of a rectangular table when codes share a row."""
    for table in root.iter("table"):
        rows = [list(row) for row in table.iter("tr")]
        if len({len(row) for row in rows}) != 1:
            continue
        for row in rows:
            codes = b.CODE.findall(" ".join(_text(cell) for cell in row))
            if len(codes) != 2:
                continue
            for cell, column in zip(row, zip(*rows)):
                items = _ITEM.findall(" ".join(_text(c) for c in column))
                match = b.CODE.findall(_text(cell))
                if items == [sku] and len(match) == 1:
                    yield match[0]


def _rank(code, sku, scopes, column, terms):
    # The innermost visible block may be a row, list entry or paragraph.
    block = next(node for node in scopes if node.tag in b.BLOCKS or node.tag == "root")
    body = _text(block)
    clause = next(part for part in _BREAK.split(body) if code in b.CODE.findall(part))
    if block in terms:
        clause = terms[block] + " " + clause
    if any(node.tag == "s" for node in scopes):
        return None
    if _REPLACED.match(clause.split(code, 1)[1]):
        return None
    only = len(b.CODE.findall(clause)) == 1
    items = set(_ITEM.findall(clause))
    if only and (_INACTIVE.search(clause) or (items and items != {sku})):
        return None
    if code in column or (only and sku in items):
        return 4
    for node in scopes:
        if node.tag in (
            "section",
            "article",
            "div",
            "aside",
            "ol",
            "ul",
            "dl",
            "table",
        ):
            context = _text(node)
            if sku in _ITEM.findall(context) and len(b.CODE.findall(context)) == 1:
                return 3
            if node.tag == "aside" and sku not in _ITEM.findall(context):
                return 0
    return 2 if only and _CURRENT.search(clause) else 1


def plain(html: str, sku: str) -> str | None:
    """Select a unique best candidate, abstaining on malformed or tied inputs."""
    try:
        markup = fragment(html)
        notice = b.parse(markup, sku)
        if notice.source != "plain":
            return None
        # Only reparse after strict length, tag, depth and entity validation.
        root = ET.fromstring("<root>" + markup.replace("<br>", "<br/>") + "</root>")
        terms = {
            dd: _text(dt)
            for dl in root.iter("dl")
            for dt, dd in zip(dl, list(dl)[1:])
            if dt.tag == "dt" and dd.tag == "dd"
        }
        column = set(_tables(root, sku))
        scopes = {code: [] for code in notice.codes}
        for node in root.iter():
            for code in b.CODE.findall(_text(node)):
                scopes[code].append(node)
        ranks = {}
        for code, path in scopes.items():
            rank = _rank(code, sku, path[::-1], column, terms)
            if rank is not None:
                ranks[code] = rank
        best = max(ranks.values(), default=0)
        winners = [k for k, value in ranks.items() if value == best and value]
        return winners[0] if len(winners) == 1 else None
    except (
        ValueError,
        KeyError,
        TypeError,
        OverflowError,
        RecursionError,
        StopIteration,
        ET.ParseError,
    ):
        return None
