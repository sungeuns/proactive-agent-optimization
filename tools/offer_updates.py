"""Build a public change notice and alternate RSS or Atom in an offline lab."""

import json
from datetime import datetime, timezone
from email.utils import format_datetime
from html import escape

from .zone_offer import sentence

MODES = ("plain", "jsonld", "product", "guid", "event", "html_event", "atom")
RSS = "application/rss+xml"
ATOM = "application/atom+xml"
HEAD = {"product": RSS, "guid": RSS, "event": RSS, "atom": ATOM}
NAME = "OfferWatch"
MIME = "text/html; charset=utf-8"


def article(sku, price, rule, serial, epoch):
    if not (
        isinstance(sku, str)
        and type(price) is int
        and price > 0
        and type(serial) is int
        and serial > 0
        and type(epoch) is int
    ):
        raise ValueError("Expected a public item and a positive change number")
    return {
        "sku": sku,
        "price": price,
        "terms": rule.copy(),
        "serial": serial,
        "published": epoch,
    }


def copy_of(row):
    return (
        f"{row['sku']} · KRW {row['price']:,}",
        sentence("KR", row["terms"], "ko"),
    )


def path(row):
    return "events/" + str(row["serial"]) + ".html"


def feed(base, rows, mode):
    kind = HEAD[mode]
    atom = kind == ATOM
    if not rows:
        raise ValueError("Empty feed")
    stamp = lambda t: datetime.fromtimestamp(t, timezone.utc)
    iso = lambda t: stamp(t).isoformat().replace("+00:00", "Z")
    root = escape(base)
    chunks = ['<?xml version="1.0" encoding="UTF-8"?>']
    if atom:
        chunks.append(
            f'<feed xmlns="http://www.w3.org/2005/Atom"><title>{NAME}</title>'
            f"<id>{root}atom.xml</id><updated>{iso(rows[0]['published'])}</updated>"
            f'<link href="{root}atom.xml" rel="self"/>'
            f"<author><name>{NAME}</name></author>"
        )
    else:
        chunks.append(
            f'<rss version="2.0"><channel><title>{NAME}</title><link>{root}</link>'
            "<description>공개 판매 조건 변경</description>"
        )
    for row in rows:
        title, detail = map(escape, copy_of(row))
        current = root + "product.html"
        notice = root + path(row)
        if atom:
            chunks.append(
                f"<entry><title>{title}</title><id>{notice}</id>"
                f"<updated>{iso(row['published'])}</updated>"
                f'<link href="{notice}"/><summary>{detail}</summary></entry>'
            )
        else:
            link = notice if mode == "event" else current
            identity = current if mode == "product" else notice
            date = format_datetime(stamp(row["published"]), usegmt=True)
            chunks.append(
                f"<item><title>{title}</title><link>{link}</link>"
                f'<guid isPermaLink="false">{identity}</guid>'
                f"<description>{detail}</description><pubDate>{date}</pubDate></item>"
            )
    chunks.append("</feed>" if atom else "</channel></rss>")
    return "\n".join(chunks)


def alternate(href, mime):
    return f'<link rel="alternate" type="{mime}" href="{escape(href)}">'


def listing(base, row, mode, *, noise="", first=""):
    if mode not in MODES:
        raise ValueError("Unknown publication")
    head = first
    if mode in HEAD:
        file = "atom.xml" if mode == "atom" else "rss.xml"
        head += alternate(file, HEAD[mode])
    target = base + (path(row) if mode == "html_event" else "product.html")
    title, detail = map(escape, copy_of(row))
    if mode == "jsonld":
        document = {
            "@context": "https://schema.org",
            "@type": "Product",
            "name": row["sku"],
            "sku": row["sku"],
            "offers": {
                "@type": "Offer",
                "url": target,
                "price": row["price"],
                "priceCurrency": "KRW",
            },
        }
        raw = json.dumps(document, separators=(",", ":")).replace("<", "\\u003c")
        head += f'<script type="application/ld+json">{raw}</script>'
    return (
        '<!doctype html><html lang="ko"><head><meta charset="utf-8">'
        f"<title>{NAME}</title>{head}</head><body>"
        f'<article><h2><a href="{escape(target)}">{title}</a></h2>'
        f"<p>{detail}</p></article><footer>{escape(noise)}</footer></body></html>"
    )


def notice(row, product):
    title, detail = map(escape, copy_of(row))
    date = datetime.fromtimestamp(row["published"], timezone.utc).isoformat()
    return (
        '<!doctype html><html lang="ko"><head><meta charset="utf-8">'
        f"<title>{title}</title></head><body><h1>{title}</h1>"
        f"<p>{date} 당시의 공개 조건입니다. 지금은 달라졌을 수 있습니다.</p>"
        f'<p>{detail}</p><a href="{escape(product)}">현재 조건 확인</a></body></html>'
    )
