"""Public sale history for an immutable KRW catalog. No per-recipient fields."""

import json
import re

from . import offerwatch_renew_firstfleet_public as catalog

app, need = catalog.app, catalog.need
number = app.number
LABEL = r"([A-Za-z0-9_-]{1,48})"
COUNT = r"([0-9]{1,16})"
STATE = {"in": "판매 중", "out": "판매 불가", "unknown": "확인 불가"}
INTENT = ("discount", "restock", "either")
MEDIA = {
    k: ("text/html" if k in ("html", "price") else "application/json")
    for k in ("blocked", "price", "join", "html", "json", "proof")
}
TITLE = '<!doctype html><html lang="ko"><meta charset="utf-8"><title>판매 상태와 가격</title><h1>{} · KRW · KR-04524</h1>'
NAME = "<h2>{}</h2>"
NOW = "<p>제{}판 · {}초 · {} · 상품 {} · 배송 {} · {}초 직전까지</p>"
ITEM = "<li>제{}판부터 {} · 합계 {}</li>"


def amount(row):
    return None if row[2] is None else row[2] + row[3]


def check_head(seq, at, status, price, fee, until):
    need(
        status in STATE
        and number(seq, 129)
        and number(at, 4102444801) < number(until, 4102444801)
    )
    if status == "in":
        number(price, 10**9)
        number(fee, 10**9, 0)
    else:
        need(price is None and fee is None)


def head(h):
    app.base.label(h["sku"])
    need(h["currency"] == "KRW" and type(h["now"]) is list and len(h["now"]) == 5)
    r = h["now"]
    check_head(r[0], r[1], h["stock"], *r[2:])


def validate(h):
    need(type(h) is dict and set(h) == {"sku", "currency", "now", "stock", "events"})
    head(h)
    events = h["events"]
    need(type(events) is list and 1 <= len(events) <= 128)
    prior = 0
    last = None
    for event in events:
        need(type(event) is list and len(event) == 3)
        seq, status, value = event
        need(prior < number(seq, 129) <= h["now"][0] and (prior or seq == 1))
        need(status in STATE and last != (status, value))
        if status == "in":
            number(value, 2 * 10**9)
        else:
            need(value is None)
        last = status, value
        prior = seq
    need(last == (h["stock"], amount(h["now"])))


def publish(sku, rows):
    need(type(rows) is list and 1 <= len(rows) <= 128)
    events = []
    prev = 0
    for i, row in enumerate(rows, 1):
        seq, at, price, fee, until, status = row
        check_head(seq, at, status, price, fee, until)
        need(seq == i and at >= prev)
        prev = at
        state = [status, amount(row)]
        if not events or state != events[-1][1:]:
            events.append([seq, *state])
    out = {
        "sku": sku,
        "currency": "KRW",
        "now": rows[-1][:5],
        "stock": rows[-1][5],
        "events": events,
    }
    validate(out)
    return out


def summary(h):
    """Last edition of each run. A later equal or larger total dominates an older total."""
    validate(h)
    peaks = []
    last = 0
    events = h["events"]
    for i, (_, kind, value) in enumerate(events):
        through = events[i + 1][0] - 1 if i + 1 < len(events) else h["now"][0]
        if kind == "out":
            last = through
        if kind != "in":
            continue
        while peaks and peaks[-1][1] <= value:
            peaks.pop()
        peaks.append([through, value])
    return {k: v for k, v in h.items() if k != "events"} | {
        "above": peaks,
        "lastOut": last,
    }


def compact(h):
    need(
        type(h) is dict
        and set(h) == {"sku", "currency", "now", "stock", "above", "lastOut"}
    )
    head(h)
    row = h["now"]
    last = number(h["lastOut"], row[0] + 1, 0)
    need((h["stock"] == "out") == (last == row[0]))
    need(type(h["above"]) is list and len(h["above"]) <= 128)
    previous, value = 0, 2 * 10**9
    for pair in h["above"]:
        need(type(pair) is list and len(pair) == 2)
        need(previous < number(pair[0], row[0] + 1) and pair[0] != last)
        need(value > number(pair[1], 2 * 10**9))
        previous, value = pair
    need((h["stock"] == "in") == (previous == row[0]))
    if h["stock"] == "in":
        need(value == amount(row))
    return h


def evidence(proof, anchor, limit):
    compact(proof)
    number(limit, 2 * 10**9)
    seq, at, p, f, until, status = anchor
    check_head(seq, at, status, p, f, until)
    row = proof["now"]
    need(seq <= row[0] and at <= row[1])
    if seq == row[0]:
        need(anchor == row + [proof["stock"]])
        return False, False
    high = (status == "in" and p + f > limit) or any(
        i > seq and v > limit for i, v in proof["above"]
    )
    return high, status == "out" or proof["lastOut"] > seq


def reason(high, out, intent):
    need(intent in INTENT)
    high = high and intent != "restock"
    out = out and intent != "discount"
    return ("both" if out else "discount") if high else ("restock" if out else None)


def decide(proof, anchor, limit, intent, now_ms):
    high, out = evidence(proof, anchor, limit)
    row = proof["now"]
    need(row[1] * 1000 <= number(now_ms, 10**13))
    if proof["stock"] != "in" or now_ms >= row[4] * 1000 or amount(row) > limit:
        return None
    return reason(high, out, intent)


def catalog_page(shop, items):
    app.base.label(shop)
    need(type(items) is list and 1 <= len(items) <= 1000)
    names = [h["sku"] for h in items]
    need(sorted(set(names)) == names)
    first = items[0]["now"][:2]
    for h in items:
        validate(h)
        need(h["now"][:2] == first)
    return {"shop": shop, "lane": catalog.LANE, "edition": first, "items": items}


def view(page, mode):
    need(mode in MEDIA and page == catalog_page(page["shop"], page["items"]))
    if mode == "blocked" and any(h["stock"] != "in" for h in page["items"]):
        return page | {"items": []}
    if mode in ("join", "proof"):
        items = []
        for h in page["items"]:
            if mode == "join" and h["stock"] != "in":
                continue
            value = summary(h)
            if mode == "join":
                value["lastOut"] = 0
            items.append(value)
        return page | {"items": items}
    return page


def money(n):
    return "—" if n is None else str(n) + "원"


def text(page, mode):
    doc = view(page, mode)
    if MEDIA[mode] == "application/json":
        return json.dumps(doc, sort_keys=True, separators=(",", ":"))
    out = [TITLE.format(page["shop"])]
    for h in page["items"]:
        seq, at, p, f, end = h["now"]
        out.extend(
            (
                NAME.format(h["sku"]),
                NOW.format(seq, at, STATE[h["stock"]], money(p), money(f), end),
            )
        )
        if mode == "html":
            out.extend(
                [
                    "<ol>",
                    *(ITEM.format(i, STATE[k], money(v)) for i, k, v in h["events"]),
                    "</ol>",
                ]
            )
    return "".join(out) + "</html>"


def parse_html(body, mode):
    names = {v: k for k, v in STATE.items()}
    status = "(" + "|".join(names) + ")"
    unit = r"(—|[0-9]{1,10}원)"

    def parse_amount(s):
        return None if s == "—" else int(s[:-1])

    m = re.match(TITLE.format(LABEL), body)
    need(m)
    items = []
    for part in body.split("<h2>")[1:]:
        sku, _, tail = part.partition("</h2>")
        hit = re.match(NOW.format(COUNT, COUNT, status, unit, unit, COUNT), tail)
        need(hit)
        i, t, state, p, f, end = hit.groups()
        row = [int(i), int(t), parse_amount(p), parse_amount(f), int(end)]
        if mode == "html":
            events = [
                [int(a), names[b], parse_amount(c)]
                for a, b, c in re.findall(ITEM.format(COUNT, status, unit), tail)
            ]
        else:
            events = [[1, names[state], amount(row)]]
        items.append(
            {
                "sku": sku,
                "currency": "KRW",
                "now": row,
                "stock": names[state],
                "events": events,
            }
        )
    doc = catalog_page(m[1], items)
    need(body == text(doc, mode))
    return doc


def parse(body, mode):
    need(mode in MEDIA and type(body) is str and 0 < len(body.encode()) <= 4194304)
    doc = (
        parse_html(body, mode)
        if MEDIA[mode] == "text/html"
        else catalog.single.loads(body)
    )
    need(
        type(doc) is dict
        and set(doc) == {"shop", "lane", "edition", "items"}
        and doc["lane"] == catalog.LANE
    )
    app.base.label(doc["shop"])
    edition = doc["edition"]
    need(
        type(edition) is list
        and len(edition) == 2
        and number(edition[0], 129)
        and number(edition[1], 4102444801)
    )
    items = doc["items"]
    need(type(items) is list and len(items) <= 1000)
    need(items or mode in ("blocked", "join"))
    values = {}
    last = ""
    for h in items:
        p = compact(h) if mode in ("proof", "join") else summary(h)
        need(last < p["sku"] and p["now"][:2] == edition)
        if mode in ("join", "blocked"):
            need(p["stock"] == "in")
        if mode == "join":
            need(not p["lastOut"])
        last = p["sku"]
        values[last] = p
    return doc["shop"], edition, values


def response(page, mode, match=None):
    body = text(page, mode)
    tag = catalog.single.tag(body)
    return {
        "status": 304 if match == tag else 200,
        "media": MEDIA[mode],
        "etag": tag,
        "body": "" if match == tag else body,
    }


def checked(result, mode, old):
    need(type(result) is dict and set(result) == {"status", "media", "etag", "body"})
    need(type(result["status"]) is int and result["media"] == MEDIA[mode])
    if result["status"] == 304:
        need(old and old["etag"] == result["etag"] and result["body"] == "")
        result = old
    need(
        result["status"] == 200
        and type(result["body"]) is str
        and result["etag"] == catalog.single.tag(result["body"])
    )
    return result, parse(result["body"], mode)
