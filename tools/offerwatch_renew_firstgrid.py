"""Render a visible local sale list and its optional equivalent Product graph."""

import argparse
import html
import json
import re
import sys
from datetime import datetime, timezone

SCHEMA = "https://schema.org"
FIELDS = {"id", "sku", "name", "price", "stock", "start", "stop"}
HEADER = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>이번 주 할인 상품</title>
<style>body{margin:auto;max-width:60rem;padding:1.4rem;color:#173d38;background:#faf9f3;font:1rem/1.65 system-ui,sans-serif}article{border-top:1px solid #8ba79e;padding:1rem .1rem}h2,p{margin:.3rem 0;overflow-wrap:anywhere}strong{color:#006457}time{font-variant-numeric:tabular-nums}</style>
</head><body><main><h1>이번 주 할인 상품</h1>
<p>표시된 행사 가격은 원화 기준이며 추가 비용이 있을 수 있습니다. 결제 전에 합계와 재고를 확인하세요. 시각은 세계 표준시입니다.</p>
"""
FOOTER = "</main></body></html>\n"


def need(value):
    if not value:
        raise ValueError("Invalid or inconsistent offer list")


def stamp(seconds):
    return (
        datetime.fromtimestamp(seconds, timezone.utc).isoformat().replace("+00:00", "Z")
    )


def checked(rows):
    need(type(rows) is list and 1 <= len(rows) <= 100)
    ids = set()
    skus = set()
    for r in rows:
        need(type(r) is dict and set(r) == FIELDS)
        for k in ("id", "price", "start", "stop"):
            need(type(r[k]) is int and 0 < r[k] < 10**15)
        need(r["start"] < r["stop"] <= 253402300799 and r["price"] < 10**10)
        need(type(r["stock"]) is bool)
        need(type(r["sku"]) is str and re.fullmatch("[0-9A-Za-z_-]{1,48}", r["sku"]))
        name = r["name"]
        need(
            type(name) is str
            and 1 <= len(name) <= 180
            and name.isprintable()
            and name == name.strip()
        )
        need(r["id"] not in ids and r["sku"] not in skus)
        ids.add(r["id"])
        skus.add(r["sku"])
    return rows


def product(r):
    return {
        "@type": "Product",
        "productID": str(r["id"]),
        "sku": r["sku"],
        "name": r["name"],
        "offers": {
            "@type": "Offer",
            "priceCurrency": "KRW",
            "price": str(r["price"]),
            "availability": SCHEMA + ("/InStock" if r["stock"] else "/OutOfStock"),
            "validFrom": stamp(r["start"]),
            "validThrough": stamp(r["stop"]),
        },
    }


def article(r):
    stock = "재고 있음" if r["stock"] else "품절"
    return (
        f"<article><h2>{html.escape(r['name'])}</h2>\n"
        f"<p>상품 번호 {r['id']} · SKU {r['sku']}</p>\n"
        f"<p>행사 가격 <strong>{r['price']:,}원</strong> · {stock}</p>\n"
        f"<p>시작 <time>{stamp(r['start'])}</time> · 종료 <time>{stamp(r['stop'])}</time></p></article>\n"
    )


def graph(rows):
    payload = {"@context": SCHEMA, "@graph": [product(r) for r in rows]}
    return (
        json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )


def render(rows, mode):
    checked(rows)
    need(mode in ("plain", "linked"))
    extra = (
        '<script type="application/ld+json">' + graph(rows) + "</script>\n"
        if mode == "linked"
        else ""
    )
    return HEADER + extra + "".join(map(article, rows)) + FOOTER


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["plain", "linked"], default="linked")
    raw = sys.stdin.buffer.read(1_000_001)
    need(len(raw) <= 1_000_000)
    print(render(json.loads(raw), parser.parse_args().mode), end="")
