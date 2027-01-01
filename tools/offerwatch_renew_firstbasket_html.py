"""A readable table of the same merchant observations, without hidden machine data."""

import re

from . import offerwatch_renew_firstbasket as relay

TITLE = '<!doctype html><html lang="ko"><meta charset="utf-8"><title>상품 관측</title><h1>{} · {}</h1><p>마감 {}초 전 · KRW</p>'
CAPTION = "<table><caption>제{}판 · {}초 · 배송료 {}원 · {}원부터 무료</caption><tr><th>ID</th><th>SKU</th><th>판매가</th></tr>"
ROW = "<tr><td>{}</td><td>{}</td><td>{}</td></tr>"
LABEL = r"([a-zA-Z0-9_-]{1,48})"
N = r"([0-9]{1,10})"


def render(doc):
    out = [TITLE.format(*relay.shape(doc))]
    for j, at, fee, threshold, values in relay.snapshots(doc):
        out.append(CAPTION.format(j, at, fee, threshold))
        for name, (key, p) in sorted(values.items()):
            out.append(
                ROW.format(
                    key, name, "미상" if p is None else f"{p}원" if p else "품절"
                )
            )
        out.append("</table>")
    return "".join(out) + "</html>"


def parse(text):
    relay.need(type(text) is str and len(text.encode()) <= relay.MAX * 2)
    first = re.match(TITLE.format(LABEL, LABEL, N), text)
    relay.need(first)
    shop, series, until = first.groups()
    frames = []
    previous = {}
    for table in text.split("<table>")[1:]:
        h = re.match(CAPTION.format(N, N, N, N), "<table>" + table)
        relay.need(h)
        current = {}
        for key, name, value in re.findall(
            ROW.format(N, LABEL, "(미상|품절|[0-9]{1,9}원)"), table
        ):
            current[int(key)] = [
                name,
                None if value == "미상" else 0 if value == "품절" else int(value[:-1]),
            ]
        edits = [[k, *v] for k, v in sorted(current.items()) if previous.get(k) != v]
        frames.append([*map(int, h.groups()), edits])
        previous = current
    doc = {
        "format": relay.FORMAT,
        "shop": shop,
        "series": series,
        "until": int(until),
        "from": 0,
        "to": len(frames),
        "frames": frames,
    }
    relay.need(render(doc) == text)
    return doc
