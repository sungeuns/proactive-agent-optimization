"""A controlled HTML grammar and JSON with the same public seller observations."""

import json
import re
from hashlib import sha256

from . import offerwatch_renew_firstwindow_signal as signal

app = signal.app
need = app.need
MEDIA = {"html": "text/html", "price": "text/html", "json": "application/json"}
HEAD = '<!doctype html><html lang="ko"><meta charset="utf-8"><title>상품 가격</title><h1>{} · KRW</h1>'
PRICE = "<p>제{}판 · {}초 · 상품 {}원 · 배송 {}원 · {}초 직전까지</p>"
ITEM = "<li>제{}판 합계 {}원</li>"
END = "</html>"


def validate(hint):
    signal.validate(hint)
    need(len(hint["recent"]) <= 16 and (not hint["ends"] or len(hint["recent"]) == 16))
    need(hint["sku"] == "INBOX-0")


def text(hint, mode):
    need(mode in MEDIA)
    validate(hint)
    if mode == "json":
        return json.dumps(hint, separators=(",", ":"), sort_keys=True)
    result = HEAD.format(hint["sku"]) + PRICE.format(*hint["now"])
    if mode == "html":
        for key, title in (("ends", "생략한 구간의 양 끝"), ("recent", "최근 최고점")):
            result += (
                "<h2>"
                + title
                + "</h2><ol>"
                + "".join(ITEM.format(*pair) for pair in hint[key])
                + "</ol>"
            )
    return result + END


def loads(s):
    return json.loads(
        s, object_pairs_hook=app.base.unique, parse_constant=app.adapter.unsupported
    )


def parse(s, mode):
    need(mode in MEDIA and type(s) is str and 0 < len(s.encode()) <= 8192)
    if mode == "json":
        obj = loads(s)
        validate(obj)
        return obj
    num = r"([0-9]{1,16})"
    m = re.search(PRICE.format(*[num] * 5), s)
    need(m is not None)
    row = list(map(int, m.groups()))
    data = {
        "sku": "INBOX-0",
        "currency": "KRW",
        "now": row,
        "ends": [],
        "recent": [[row[0], sum(row[2:4])]],
    }
    if mode == "html":
        lists = re.findall(r"<ol>(.*?)</ol>", s)
        need(len(lists) == 2)
        for k, frag in zip(("ends", "recent"), lists, strict=True):
            data[k] = [
                list(map(int, pair)) for pair in re.findall(ITEM.format(num, num), frag)
            ]
    need(s == text(data, mode))
    return data


def tag(s):
    return '"' + sha256(s.encode()).hexdigest() + '"'


def response(hint, mode, match=None):
    s = text(hint, mode)
    token = tag(s)
    return {
        "status": 304 if token == match else 200,
        "etag": token,
        "media": MEDIA[mode],
        "body": "" if token == match else s,
    }


def checked(result, mode, previous):
    need(type(result) is dict and set(result) == {"status", "etag", "media", "body"})
    need(result["media"] == MEDIA[mode] and type(result["status"]) is int)
    if result["status"] == 304:
        need(previous and result["etag"] == previous["etag"] and result["body"] == "")
        result = previous
    need(
        result["status"] == 200
        and result["media"] == MEDIA[mode]
        and result["etag"] == tag(result["body"])
    )
    hint = parse(result["body"], mode)
    return result, hint
