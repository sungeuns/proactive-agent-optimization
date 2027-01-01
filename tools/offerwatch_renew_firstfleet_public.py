"""One immutable product roster, one shop and one KRW delivery profile per reader."""

import json
import re

from . import offerwatch_renew_firstecho_public as single

signal, app, need = single.signal, single.app, single.need
MEDIA = single.MEDIA
HEAD = '<!doctype html><html lang="ko"><meta charset="utf-8"><title>가격 변동</title><h1>{} · KRW · KR-04524</h1>'
NAME = "<h2>{}</h2>"
LANE = "KR-04524"
LABEL = r"([A-Za-z0-9_-]{1,48})"
NUM = r"([0-9]{1,16})"


def validate(page):
    need(
        type(page) is dict
        and set(page) == {"shop", "lane", "items"}
        and page["lane"] == LANE
    )
    app.base.label(page["shop"])
    items = page["items"]
    need(type(items) is list and 1 <= len(items) <= 1000)
    last = ""
    for h in items:
        signal.validate(h)
        need(last < h["sku"] and h["now"][:2] == items[0]["now"][:2])
        need(len(h["recent"]) <= 16 and (not h["ends"] or len(h["recent"]) == 16))
        last = h["sku"]


def groups(shop, items, size):
    app.number(size, 1001)
    page = {"shop": shop, "lane": LANE, "items": sorted(items, key=lambda h: h["sku"])}
    validate(page)
    return {
        str(i // size): page | {"items": page["items"][i : i + size]}
        for i in range(0, len(items), size)
    }


def text(page, mode):
    need(mode in MEDIA)
    validate(page)
    if mode == "json":
        return json.dumps(page, sort_keys=True, separators=(",", ":"))
    parts = [HEAD.format(page["shop"])]
    for h in page["items"]:
        parts.append(NAME.format(h["sku"]) + single.PRICE.format(*h["now"]))
        if mode == "html":
            for k, name in (("ends", "생략한 구간의 양 끝"), ("recent", "최근 최고점")):
                parts.append(
                    "<p>"
                    + name
                    + "</p><ol>"
                    + "".join(single.ITEM.format(*pair) for pair in h[k])
                    + "</ol>"
                )
    return "".join(parts) + single.END


def parse(body, mode):
    need(type(body) is str and 0 < len(body.encode()) <= 4194304 and mode in MEDIA)
    if mode == "json":
        page = single.loads(body)
        validate(page)
        return page
    m = re.match(HEAD.format(LABEL), body)
    need(m is not None)
    page = {"shop": m[1], "lane": LANE, "items": []}
    for part in body.split("<h2>")[1:]:
        sku, _, detail = part.partition("</h2>")
        hit = re.match(single.PRICE.format(*[NUM] * 5), detail)
        need(hit is not None)
        row = list(map(int, hit.groups()))
        h = {
            "sku": sku,
            "now": row,
            "currency": "KRW",
            "recent": [[row[0], sum(row[2:4])]],
            "ends": [],
        }
        if mode == "html":
            lists = re.findall(r"<ol>(.*?)</ol>", detail)
            for k, frag in zip(("ends", "recent"), lists, strict=True):
                h[k] = [
                    list(map(int, p))
                    for p in re.findall(single.ITEM.format(NUM, NUM), frag)
                ]
        page["items"].append(h)
    need(body == text(page, mode))
    return page


def response(page, mode, match=None):
    body = text(page, mode)
    etag = single.tag(body)
    return {
        "status": 304 if etag == match else 200,
        "etag": etag,
        "media": MEDIA[mode],
        "body": "" if etag == match else body,
    }


def checked(reply, mode, previous):
    need(type(reply) is dict and set(reply) == {"status", "media", "etag", "body"})
    need(type(reply["status"]) is int and reply["media"] == MEDIA[mode])
    if reply["status"] == 304:
        need(previous and reply["etag"] == previous["etag"] and reply["body"] == "")
        reply = previous
    need(
        reply["status"] == 200
        and reply["media"] == MEDIA[mode]
        and reply["etag"] == single.tag(reply["body"])
    )
    return reply, parse(reply["body"], mode)
