"""Prepare six views on one confirmed timeline. HTML grammar is controlled."""

import gzip
import json
import re

from tools import offerwatch_renew_firstwindow as app

need = app.need
MODES = ("current", "broad", "sixteen", "all", "html", "json")
LINE = "<h1>INBOX-0 · KRW</h1><p>제{}판 · {}초 · 상품 {}원 · 배송 {}원 · {}초 직전까지</p><p>{}판 이후 최고 결제액은 {}판의 {}원</p>"


def peaks(rows):
    kept = []
    for seq, _, price, fee, _ in rows:
        while kept and kept[-1][1] <= price + fee:
            kept.pop()
        kept.append([seq, price + fee])
    return kept


def wire(mode, rows, reply):
    body = {k: reply[k] for k in ("sku", "currency", "now")}
    if mode == "json":
        body = reply
    elif mode == "html":
        return LINE.format(*reply["now"], reply["after"], *reply["peak"]).encode()
    elif mode == "all":
        body["history"] = rows[:-1]
    elif mode == "broad":
        body["max"] = peaks(rows)[0][1]
    elif mode == "sixteen":
        body["peaks"] = peaks(rows)[-16:]
    else:
        need(mode == "current")
    return json.dumps(body, separators=(",", ":")).encode()


def read(mode, data, prior, limit):
    if mode == "html":
        m = re.fullmatch(LINE.format(*[r"([0-9]+)"] * 8), data.decode())
        need(m is not None)
        v = list(map(int, m.groups()))
        doc = {
            "sku": "INBOX-0",
            "currency": "KRW",
            "now": v[:5],
            "after": v[5],
            "peak": v[6:],
        }
    else:
        doc = json.loads(data)
    if mode in ("json", "html"):
        return app.eligible(prior, doc, limit)
    high = sum(prior[2:4]) > limit
    if mode == "all":
        high |= any(r[0] > prior[0] and sum(r[2:4]) > limit for r in doc["history"])
    elif mode == "broad":
        high |= doc["max"] > limit
    elif mode == "sixteen":
        high |= any(i > prior[0] and v > limit for i, v in doc["peaks"])
    else:
        need(mode == "current")
    return high and sum(doc["now"][2:4]) <= limit


def masked(mode, rows, prior, watch, quote, t):
    data = wire(mode, rows, quote["extensions"][app.EXT])
    hit = read(mode, data, prior, watch["limit"])
    stop = min(
        rows[-1][-1] * 1000,
        watch["until"] * 1000,
        quote["checked_ms"] + app.base.MAX_AGE,
    )
    return {
        "at": t,
        "candidate": hit and t < stop,
        "bytes": len(data),
        "gzip": len(gzip.compress(data, compresslevel=6, mtime=0)),
    }
