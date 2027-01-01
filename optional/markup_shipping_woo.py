"""Pipe four byte-paired Ipsum pages per item and phase from one temporary shop."""

import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout

from tools.sale_times import require

from . import counter_woo as woo

SKUS = {"10": "LEAD-A", "11": "LEAD-B", "12": "LEAD-C", "13": "LEAD-D"}
LD = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.DOTALL)
MAIN = re.compile(r"<main\b[^>]*>")
GRAPH = re.compile(r'"@graph"\s*:\s*\[\s*')
DETAIL = re.compile(r'"shippingDetails"\s*:\s*\[\s*')
DESTINATION = [{"@type": "DefinedRegion", "addressCountry": "KR"}]


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "Repeated JSON field")
    return obj


DECODER = json.JSONDecoder(object_pairs_hook=unique)


def single(values):
    require(len(values) == 1, "Unexpected page shape")
    return values[0]


def paired(html, sku, cost):
    """Edit only exact spans in the native script. Keep its original escaping."""
    require(type(cost) is int and cost in (2500, 4000))
    reader = woo.Reading()
    reader.feed(html)
    reader.close()
    require(reader.skus == [sku] and reader.ld == 1 and reader.amounts)
    require('data-shipping="KR"' not in html)
    tag = single(list(LD.finditer(html)))
    body = tag[1]
    graph = DECODER.decode(body)
    breadcrumb, product = graph["@graph"]
    require(breadcrumb["@type"] == "BreadcrumbList")
    require(product["@type"] == "Product" and product["sku"] == sku)
    offer = single(product["offers"])
    require(
        offer["@type"] == "Offer"
        and offer["availability"] == "https://schema.org/InStock"
    )
    require(
        offer["priceCurrency"] == "KRW" and re.fullmatch("[1-9][0-9]*", offer["price"])
    )
    unit = int(offer["price"])
    require(reader.amounts[-1] == unit, "Main price disagrees with Offer")
    detail = single(offer["shippingDetails"])
    require(
        detail == {"@type": "OfferShippingDetails", "shippingDestination": DESTINATION}
    )
    require(not list(woo.nested(graph, "shippingRate")))
    shipping = cost if unit < 100000 else 0

    # Strip the Product and its separating comma. Retain the native breadcrumb.
    start = single(list(GRAPH.finditer(body))).end()
    first, left = DECODER.raw_decode(body, start)
    comma = re.compile(r"\s*,\s*").match(body, left)
    require(first == breadcrumb and comma)
    second, right = DECODER.raw_decode(body, comma.end())
    require(second == product)
    plain = body[:left] + body[right:]
    require(DECODER.decode(plain) == graph | {"@graph": [breadcrumb]})
    a = html[: tag.start(1)] + plain + html[tag.end(1) :]

    # Construct the tariff without access to the cart, the fee or the budget.
    pos = single(list(DETAIL.finditer(body))).end()
    obj, end = DECODER.raw_decode(body, pos)
    require(obj == detail and left < pos < end < right and body[end - 1] == "}")
    amount = {"@type": "MonetaryAmount", "value": shipping, "currency": "KRW"}
    added = ',"shippingRate":' + json.dumps(amount, separators=(",", ":"))
    insert_at = tag.start(1) + end - 1
    c = html[:insert_at] + added + html[insert_at:]
    detail["shippingRate"] = amount
    require(DECODER.decode(single(LD.findall(c))) == graph)

    main = single(list(MAIN.finditer(a)))
    require(a.count("</main>") == 1 and a.index("</main>") > main.end())
    visible = f'<p data-shipping="KR">배송비 {shipping:,}원</p>'
    d = a[: main.end()] + visible + a[main.end() :]
    return unit, shipping, {"A": a, "B": html, "C": c, "D": d}


def record(phase, key, rendered, snap, previous):
    sku = SKUS[key]
    require(
        rendered["theme"] == "ipsum" and rendered["template"] == "template-canvas.php"
    )
    require(rendered["sku"] == sku and rendered["summary_calls"] == 1)
    unit, shipping, pages = paired(rendered["html"], sku, snap["cost"])
    fee = 2200 if phase == "fee" else 0
    expected = {
        "sku": sku,
        "unit": unit,
        "shipping": shipping,
        "fee": fee,
        "total": unit + shipping + fee,
    }
    # Each phase independently opens a fresh one-item Store API cart per SKU.
    cart = snap["items"][key]
    require(cart == expected == previous[phase][key]["cart"], "Cart mismatch")
    return {"phase": phase, "key": key, **cart, "pages": pages}


def stream(output):
    prior = json.loads(woo.REPORT.read_bytes())
    require(prior["orders"] == 0)
    # The fixture checks the order count again when closing the live store.
    with woo.fixture() as get, ThreadPoolExecutor(max_workers=4) as pool:
        for phase in woo.STEPS:
            snap = get(phase)
            jobs = pool.map(get, ("render:" + k for k in SKUS))
            for key, rendered in zip(SKUS, jobs, strict=True):
                row = record(phase, key, rendered, snap, prior["phases"])
                output.write(
                    json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode(
                        "utf-8"
                    )
                    + b"\n"
                )
                output.flush()


if __name__ == "__main__":
    destination = sys.stdout.buffer
    with redirect_stdout(sys.stderr):
        stream(destination)
