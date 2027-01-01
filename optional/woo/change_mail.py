"""Synthetic public shipping changes on two loopback-only SMTP and IMAP paths."""

import re
import smtplib
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser

from optional.inbox_lab import HOST, Box
from optional.native_trials import now
from pao.core import require
from tools.basket_choice import estimate

from .inbox_transport import fetch, ids, select
from .receipt_trial import wait
from .surprise_mail import parse as forecast

TITLE = "Shipping update for Example UTC"
OWNER = "Offline lab <owner@example.invalid>"
# Identical visible content, including the revision and the coupon basis.
COPY = (
    "SKU UTC | Update {rev} | Price KRW {price} | Delivery KRW {fee} | "
    "Free from KRW {minimum} {basis} coupon"
)
TYPED = (
    '<p data-sku="UTC" data-rev="{rev}" data-price-krw="{price}" '
    'data-fee-krw="{fee}" data-min-krw="{minimum}" data-basis="{basis}">'
)
FIELDS = ("rev", "price", "fee", "minimum", "basis")


def html(record, typed):
    require(set(record) == set(FIELDS))
    require(
        all(type(record[k]) is int and 1 <= record[k] <= 999999 for k in FIELDS[:-1])
    )
    require(record["basis"] in ("before", "after"))
    return (TYPED.format(**record) if typed else "<p>") + COPY.format(**record) + "</p>"


def send(box, index, typed, record, zero):
    require(type(box) is Box and index in (0, 1))
    mail = EmailMessage()
    mail["From"] = OWNER
    mail["To"] = f"buyer{index}@example.invalid"
    mail["Subject"] = TITLE
    mail.set_content(html(record, typed), subtype="html", charset="utf-8")
    start = now() - zero
    with smtplib.SMTP(HOST, box.smtp, local_hostname="localhost", timeout=3) as client:
        require(not client.send_message(mail))
        ack = now() - zero
    return [start, ack]


def extract(raw, index, typed):
    require(type(raw) is bytes and 0 < len(raw) <= 65536)
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    require(
        not msg.defects
        and not msg.is_multipart()
        and msg.get_content_type() == "text/html"
    )
    for k, v in [
        ("From", OWNER),
        ("Subject", TITLE),
        ("To", f"buyer{index}@example.invalid"),
    ]:
        require(msg.get_all(k, []) == [v])
    require(msg.get_content_charset() == "utf-8")
    body = msg.get_content().removesuffix("\n").removesuffix("\r")
    values = {k: r"([1-9][0-9]{0,5})" for k in FIELDS[:-1]}
    values["basis"] = "(before|after)"
    pattern = (
        TYPED.format(**values)
        if typed
        else "<p>" + COPY.replace("|", r"\|").format(**values)
    )
    match = re.match(pattern, body)
    require(match is not None)
    result = dict(zip(FIELDS, match.groups(), strict=True))
    for k in FIELDS[:-1]:
        result[k] = int(result[k])
    require(html(result, typed) == body)
    return result


def worth_checking(record):
    rule = {
        "fee": record["fee"],
        "minimum": record["minimum"],
        "before_coupon": record["basis"] == "before",
    }
    return estimate(record["price"], 10000, rule)["use"] <= 100000


def read(box, index, typed, prior, zero, arrivals):
    epoch, last = prior
    wait(zero, -950)
    with box.connect(index) as conn:
        _, present = select(conn)
        require(present == epoch and not ids(conn, last))
        ready = now() - zero
        require(ready < 0)
        searches = 0
        while (remaining := zero + 10600 - now()) > 0:
            # A periodic UID reconciliation also closes races between SEARCH and IDLE.
            with conn.idle(duration=min(0.7, remaining / 1000)) as stream:
                for tag, _ in stream:
                    if tag == "EXISTS":
                        break
            searches += 1
            for uid in ids(conn, last):
                raw = fetch(conn, uid)
                subject = BytesParser(policy=policy.default).parsebytes(
                    raw, headersonly=True
                )["Subject"]
                if subject == TITLE:
                    event = {"change": extract(raw, index, typed)}
                else:
                    event = {"hint": forecast(raw, index, typed) * 1000 - zero}
                arrivals.append(event | {"bytes": len(raw), "read": now() - zero})
                last = uid
        return {"ready": ready, "searches": searches, "events": arrivals}
