"""One change across a synthetic KR price list. Local mailboxes and no clickable content."""

import re
import smtplib
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser

from optional.inbox_lab import HOST, Box
from optional.native_trials import now
from pao.core import require
from tools import rule_notice, shipping_update
from tools.rule_match import Index

from .inbox_transport import ids, select
from .receipt_trial import wait

FROM = "store@example.invalid"
SUBJECT = "KR shipping update"
KEYS = ("single", "parallel", "digest", "tag", "common", "cached", "delta", "recover")
ITEM = re.compile(r"(?:<p>|<p [^>]*>)SKU ([A-Z0-9-]+) \|")
MULTI = ("single", "parallel")


def documents(key, current, prior):
    if key == "common":
        return [rule_notice.render(current)]
    if key in ("recover", "delta"):
        return [rule_notice.render(current, prior)]
    if key == "cached":
        return [rule_notice.render(current).split("\n")[0]]
    terms = current["rule"]
    lines = [
        shipping_update.html(
            sku,
            {
                "rev": current["rev"],
                "price": price,
                "fee": terms["fee"],
                "minimum": terms["minimum"],
                "basis": "before" if terms["before_coupon"] else "after",
            },
            typed=key == "tag",
        )
        for sku, price in current["prices"].items()
    ]
    return lines if key in MULTI else ["\n".join(lines)]


def wire(index, body):
    require(type(index) is int and 0 <= index < 8)
    m = EmailMessage(policy=policy.SMTP)
    m["From"] = FROM
    m["To"] = f"buyer{index}@example.invalid"
    m["Subject"] = SUBJECT
    m.set_content(body, subtype="html", charset="utf-8", cte="quoted-printable")
    return m.as_bytes()


def body_of(index, raw):
    require(type(raw) is bytes and 0 < len(raw) <= 131072)
    m = BytesParser(policy=policy.default).parsebytes(raw)
    require(
        not m.defects
        and not m.is_multipart()
        and m.get_content_type() == "text/html"
        and m.get_content_charset() == "utf-8"
    )
    for field, s in (
        ("From", FROM),
        ("To", f"buyer{index}@example.invalid"),
        ("Subject", SUBJECT),
    ):
        require(m.get_all(field, []) == [s])
    return m.get_content().replace("\r\n", "\n").removesuffix("\n")


def decode(key, old, body):
    if key in ("common", "delta", "recover"):
        return rule_notice.apply(old, body)
    if key == "cached":
        require(body.startswith("<p>") and body.endswith("</p>"))
        match = rule_notice.HEADER.fullmatch(body[3:-4])
        require(match and match[1] == old["group"] and int(match[2]) > old["rev"])
        return old | {
            "rev": int(match[2]),
            "rule": {
                "fee": int(match[3]),
                "minimum": int(match[4]),
                "before_coupon": match[5] == "before",
            },
        }
    prices = {}
    rule = rev = None
    for row in body.split("\n"):
        m = ITEM.match(row)
        require(m and m[1] in old["prices"] and m[1] not in prices)
        item = shipping_update.parse(m[1], row)
        require((key == "tag") == row.startswith("<p data-"))
        prices[m[1]] = item["price"]
        terms = {
            "fee": item["fee"],
            "minimum": item["minimum"],
            "before_coupon": item["basis"] == "before",
        }
        require(rev is None or (rev == item["rev"] and rule == terms))
        rule = terms
        rev = item["rev"]
    require(rev > old["rev"])
    require(len(prices) == 1 if key in MULTI else prices.keys() == old["prices"].keys())
    return old | {"rev": rev, "rule": rule, "prices": prices}


def candidates(doc, registered):
    require(doc["prices"].keys() <= registered.keys())
    names = list(doc["prices"])
    idx = Index([(doc["prices"][sku], *registered[sku]) for sku in names])
    return [names[i] for i in sorted(idx.match(doc["rule"]))]


def send(box, index, zero, payloads):
    require(type(box) is Box)
    output = []
    with smtplib.SMTP(HOST, box.smtp, local_hostname="localhost", timeout=6) as smtp:
        for i, body in payloads:
            raw = wire(index, body)
            start = now() - zero
            require(not smtp.sendmail(FROM, f"buyer{index}@example.invalid", raw))
            output.append([i, start, now() - zero, len(raw)])
    return output


def fetch_many(m, new):
    ok, records = m.uid("FETCH", ",".join(map(str, new)), "(UID FLAGS BODY.PEEK[])")
    require(ok == "OK")
    found = {}
    for part in records:
        if isinstance(part, tuple):
            header, raw = part
            uid = int(re.search(rb"UID ([0-9]+) ", header)[1])
            require(uid in new and uid not in found and b"\\Seen" not in header)
            found[uid] = raw
    require(sorted(found) == new)
    return [found[uid] for uid in new]


def listen(box, index, key, prior, zero, old, refresh, on_candidate):
    valid, last = prior
    wait(zero, -1100)
    registered = dict.fromkeys(old["prices"], (10000, 100000))
    with box.connect(index) as conn:
        _, epoch = select(conn)
        require(epoch == valid and not ids(conn, last))
        ready = now() - zero
        require(ready < 0)
        expected = len(registered) if key in MULTI else 1
        records = []
        searches = batches = 0
        lookup = None
        seen = set()
        while len(records) < expected and now() - zero < 12500:
            with conn.idle(duration=0.45) as stream:
                for tag, _ in stream:
                    if tag == "EXISTS":
                        break
            new = ids(conn, last)
            searches += 1
            if not new:
                continue
            batches += 1
            for raw in fetch_many(conn, new):
                text = body_of(index, raw)
                doc = decode(key, old, text)
                read = now() - zero
                if doc is None and key == "recover":
                    doc = refresh()
                    lookup = now() - zero
                picks = [] if doc is None else candidates(doc, registered)
                at = now() - zero
                pos = None
                if key in MULTI:
                    sku = next(iter(doc["prices"]))
                    require(sku not in seen)
                    seen.add(sku)
                    pos = list(registered).index(sku)
                records.append([pos, read, at, len(raw), picks])
                for sku in picks:
                    on_candidate(sku)
            last = new[-1]
        require(len(records) == expected)
        return {
            "ready": ready,
            "searches": searches,
            "batches": batches,
            "reads": records,
            "refresh": lookup,
        }
