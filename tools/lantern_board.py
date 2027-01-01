"""One pre-approved public WordPress page. Strict offline interpretation only."""

import re
from dataclasses import dataclass
from datetime import datetime

from .lantern_bulletin import CODE, KST, SKU
from .lantern_bulletin_agent import Subscription
from .lantern_cart import integer, need

LIMIT = 442
_ID = r"[1-9][0-9]{0,8}"
_HEAD = re.compile(
    r"<h3>공개 쿠폰</h3><p>할인 코드 <strong( data-ow-code(?:=\"\")?)?>"
    r"([A-Z]{4}[0-9]{4})</strong></p><p>사용 기한 "
    r"(20[0-9]{2}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2} KST)</p>"
    r"<p>대상 상품 ([1-9][0-9]{0,2})개</p><ul>"
)
_ROW = re.compile(rf"<li>({_ID}) ({SKU.pattern})</li>")


def valid_id(i):
    return integer(i) and 1 <= i <= 999999999


def stamp(end):
    need(integer(end) and end < 4200000000)
    value = datetime.fromtimestamp(end, KST)
    need(2002 <= value.year <= 2099)
    return value.strftime("%Y-%m-%d %H:%M:%S KST")


@dataclass(frozen=True)
class Board:
    code: str
    end: int
    items: tuple
    marked: bool

    def validate(self):
        need(type(self.code) is str and CODE.fullmatch(self.code))
        need(type(self.marked) is bool and stamp(self.end))
        need(type(self.items) is tuple and 1 <= len(self.items) <= LIMIT)
        last, seen = 0, set()
        for pair in self.items:
            need(type(pair) is tuple and len(pair) == 2)
            pid, sku = pair
            need(valid_id(pid) and pid > last)
            need(type(sku) is str and SKU.fullmatch(sku) and sku not in seen)
            last = pid
            seen.add(sku)

    def render(self, *, public):
        need(public is True)
        self.validate()
        marker = " data-ow-code" if self.marked else ""
        return "\n".join(
            (
                "<h3>공개 쿠폰</h3>",
                f"<p>할인 코드 <strong{marker}>{self.code}</strong></p>",
                f"<p>사용 기한 {stamp(self.end)}</p>",
                f"<p>대상 상품 {len(self.items)}개</p>",
                "<ul>",
                *(f"<li>{pid} {sku}</li>" for pid, sku in self.items),
                "</ul>",
            )
        )


def parse(html):
    """Read all rows before accepting a match, including on the last row."""
    need(type(html) is str and 0 < len(html) <= 32768)
    text = re.sub(r">[ \t\r\n]+<", "><", html.strip(" \r\n\t"))
    match = _HEAD.match(text)
    need(match)
    marker, code, date, count = match.groups()
    end = int(
        datetime.strptime(date, "%Y-%m-%d %H:%M:%S KST").replace(tzinfo=KST).timestamp()
    )
    need(stamp(end) == date and int(count) <= LIMIT)
    pos = match.end()
    items = []
    for _ in range(int(count)):
        item = _ROW.match(text, pos)
        need(item)
        items.append((int(item[1]), item[2]))
        pos = item.end()
    need(text[pos:] == "</ul>")
    board = Board(code, end, tuple(items), bool(marker))
    board.validate()
    return board


@dataclass(frozen=True)
class Page:
    """Pinned by a trusted host. Never use the address from an incoming notice."""

    merchant: str
    page: int
    slug: str
    link: str

    def path(self):
        need(
            type(self.merchant) is str
            and re.fullmatch(r"[a-z][a-z0-9-]{0,47}", self.merchant)
        )
        need(valid_id(self.page))
        need(
            type(self.slug) is str and re.fullmatch(r"[a-z][a-z0-9-]{0,79}", self.slug)
        )
        need(type(self.link) is str and 1 <= len(self.link) <= 2048)
        return f"/wp/v2/pages/{self.page}?_fields=id,slug,status,link,content"

    def body(self, merchant, path, fresh, data):
        need(self.path() == path and self.merchant == merchant and fresh is True)
        need(type(data) is dict and valid_id(data["id"]) and data["id"] == self.page)
        need(
            data["slug"] == self.slug
            and data["link"] == self.link
            and data["status"] == "publish"
        )
        content = data["content"]
        need(type(content) is dict and content["protected"] is False)
        need(type(content["rendered"]) is str and len(content["rendered"]) <= 32768)
        return content["rendered"]


def find(watch, html, now, *, marked, permitted):
    """Return a candidate only. The host must still verify a private fresh cart."""
    try:
        need(type(watch) is Subscription and permitted is True)
        need(integer(now) and watch.start <= now and now + 600 <= watch.until)
        board = parse(html)
        need(board.marked is marked and now + 600 <= board.end * 1000)
        need((watch.item, watch.sku) in board.items)
        watch.watch(board.code, board.end)
        return {"code": board.code, "end": board.end}
    except (ValueError, TypeError, AttributeError, OverflowError, OSError):
        return None
