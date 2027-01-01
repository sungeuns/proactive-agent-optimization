"""Offline full-page vs Store API campaign-identity trial in a disposable Woo shop."""

import gzip
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median
from unittest.mock import patch

from . import catch_bridge_woo as base
from .lantern_latch_pulse_http import ROOT, digest, need

PLAN = ROOT / "research/catch-field-woo-plan.ko.md"
FILE = ROOT / "results/measured/catch-field-woo.json"
PHP = Path(__file__).with_suffix(".php")
HOOK = PHP.with_name("catch_field_woo_offer.php")
MODES = ("page", "page-meta", "page-api", "page-extra", "api", "api-extra")
encode, exact = base.encode, base.exact


class Shop(base.Shop):
    def __init__(self, site, stack):
        self.site = site
        super().__init__(site, stack)

    def call(self, op):
        site = self.site
        base.shop.woo._check(site)
        need(op in (*MODES, "draft", "cart-draft"))
        run = subprocess.run(
            [*site.php, PHP, op],
            cwd=site.site,
            env=site.env,
            capture_output=True,
            check=False,
            timeout=20,
        )
        if run.returncode or not run.stdout:
            raise RuntimeError(
                f"Guest {op} failed at {run.returncode}. {len(run.stdout)} output. {len(run.stderr)} diagnostic bytes"
            )
        return json.loads(run.stdout)


A, B = base.ORDINARY, base.FRESH
CASES = {
    "known": A,
    "reprice": (96000, *A[1:]),
    "extend": (95000, -120, 900, True, "E1"),
    "shift": (95000, -60, 600, True, "E1"),
    "resume": A,
    "same_price": B,
    "new_price": (96000, *B[1:]),
    "new_period": (95000, -60, 600, True, "E2"),
    "renew": B,
    "stock": (95000, -120, 600, False, "E2"),
    "shipping": B,
    "ended": base.REGULAR,
    "missing": (*B[:-1], ""),
    "stale_code": A,
    "false_code": B,
    "draft": B,
}
TARGETS = {"same_price", "new_price", "new_period", "renew"}
FAULTS = {"missing", "stale_code", "false_code"}
CHECKS = ("always", "price", "ld", "native", "meta", "inline", "api")
SKU = "SKU0000"


def public_fields(item):
    need(
        item["sku"] == SKU
        and item["prices"]["currency_code"] == "KRW"
        and item["prices"]["currency_minor_unit"] == 0
    )
    return [
        int(item["prices"]["price"]),
        item["is_in_stock"],
        item["on_sale"],
        item["extensions"].get("ow-field") or None,
    ]


def inline_record(body):
    """Read literal JSON from the theme. Never run the embedded program."""
    hits = []
    decoder = json.JSONDecoder()
    for match in re.finditer(r'\{"id":\d+,"name":', body):
        try:
            candidate, _ = decoder.raw_decode(body, match.start())
        except ValueError:
            continue
        if candidate.get("sku") == SKU and "prices" in candidate:
            hits.append(public_fields(candidate))
    need(len(hits) == 1)
    return hits[0]


def parse_page(body):
    need("<head" in body and "</body>" in body and "</html>" in body)
    head = body.partition("</head>")[0]
    ld_docs = re.findall(
        r'<script type="application/ld[+]json">(.*?)</script>', body, re.DOTALL
    )
    products = [
        item
        for doc in ld_docs
        for item in json.loads(doc)["@graph"]
        if item.get("@type") == "Product" and item.get("sku") == SKU
    ]
    (product,) = products
    (offer,) = product["offers"]
    need(offer["@type"] == "Offer" and offer["priceCurrency"] == "KRW")
    meta = re.findall(
        r'<meta name="offerwatch-sale" content="([A-Za-z0-9_.-]{1,64})" data-start="(\d+)" data-end="(\d+)">',
        head,
    )
    need(len(meta) == body.count('name="offerwatch-sale"') <= 1)
    marker = None
    if meta:
        ((key, start, end),) = meta
        marker = {"episode": key, "start": int(start), "end": int(end)}
    # This lab product has a known regular price. Never pick an unrelated card.
    prices = re.findall(r"<ins[^>]*><span[^>]*><bdi>([0-9,]+)<span ", body)
    if prices:
        (price,) = prices
        amount = int(price.replace(",", ""))
    else:
        need("<bdi>120,000<span " in body)
        amount = 120000
    visible = [amount, bool(prices)]
    ld = [
        int(offer["price"]),
        offer["availability"].split("/")[-1],
        offer.get("validFrom"),
        offer.get("validThrough"),
    ]
    return {
        "visible": visible,
        "meta": marker,
        "ld": ld,
        "ld_digest": digest(encode(product)),
        "inline": inline_record(body),
    }


def project(response):
    record = dict(response)
    body = record.pop("body")
    raw = body.encode()
    record.update(
        size=len(raw),
        gzip=len(gzip.compress(raw, compresslevel=6, mtime=0)),
        sha=digest(raw),
    )
    if record["status"] == 404:
        need('name="offerwatch-sale"' not in body and "SKU0000" not in body)
        return record
    need(record["status"] == 200)
    if "product" in record:
        record.update(parse_page(body))
    else:
        item = json.loads(body)
        record["native"] = public_fields(item)
        item.pop("extensions")
        record["without_extensions"] = digest(encode(item))
    return record


def collect(site, label, pool):
    print(label, flush=True)
    site.write([A, None])
    if label in ("resume", "renew"):
        site.write([base.REGULAR, None])
    site.write([CASES[label], None], fee=7000 if label == "shipping" else 4000)
    if label == "draft":
        exact(site.call("draft"), {"status": "draft"})
    pending = {mode: pool.submit(site.call, mode) for mode in MODES}
    cart = site.call("cart-draft") if label == "draft" else site.quote()
    responses = {}
    for mode, future in pending.items():
        try:
            responses[mode] = project(future.result())
        except Exception as e:
            raise RuntimeError(f"{label}/{mode}") from e
    return {"cart": cart, "views": responses}


def measure(labels=CASES):
    with (
        patch.object(base, "Shop", Shop),
        base.store() as site,
        ThreadPoolExecutor(3) as pool,
    ):
        trials = {key: collect(site, key, pool) for key in labels}
    return {
        "versions": site.versions,
        "before": site.before,
        "after": site.after,
        "anchor": site.anchor,
        "cases": trials,
    }


def sources():
    return {
        "plan": digest(PLAN.read_bytes()),
        "php": digest(PHP.read_bytes()),
        "hook": digest(HOOK.read_bytes()),
        "runner": digest(Path(__file__).read_bytes()),
        "shared": base.sources(),
    }


def check_snapshot(name, row, anchor):
    price, start, end, stock, code = CASES[name]
    sale = price < 120000
    field = (
        {"episode": code, "start": anchor + start, "end": anchor + end}
        if sale and code
        else None
    )
    views = row["views"]
    need(set(views) == set(MODES))
    cost = 7000 if name == "shipping" else 4000
    for key, response in views.items():
        html = key.startswith("page")
        need(
            len(bytes.fromhex(response["sha"])) == 32
            and response["size"] > 0
            and response["gzip"] > 0
        )
        need(response["status"] == (404 if name == "draft" else 200))
        if html:
            need(
                response["theme"] == "ipsum"
                and response["template"] == "template-canvas.php"
            )
            need(response["product"] is (name != "draft"))
        if name == "draft":
            need(
                set(response)
                == {"size", "gzip", "status", "sha"}
                | ({"template", "theme", "product"} if html else set())
            )
            continue
        need(response["gzip"] < response["size"])
        value = [
            price,
            stock,
            sale,
            field if key in ("page-api", "page-extra", "api-extra") else None,
        ]
        if html:
            info = [price, "InStock" if stock else "OutOfStock"]
            for point in (start, end):
                info.append(
                    datetime.fromtimestamp(
                        anchor + point, timezone(timedelta(hours=9))
                    ).isoformat()
                    if sale
                    else None
                )
            exact(response["ld"], info)
            exact(response["visible"], [price, sale])
            exact(
                response["meta"], field if key in ("page-meta", "page-extra") else None
            )
            exact(response["inline"], value)
            need(len(bytes.fromhex(response["ld_digest"])) == 32)
            need(response["ld_digest"] == views["page"]["ld_digest"])
        else:
            exact(response["native"], value)
            need(len(bytes.fromhex(response["without_extensions"])) == 32)
            need(response["without_extensions"] == views["api"]["without_extensions"])
    cart = row["cart"]
    if name == "draft":
        exact(
            cart,
            {
                "empty": True,
                "status": 400,
                "code": "woocommerce_rest_product_not_purchasable",
            },
        )
        return
    need(anchor * 1000 <= cart["at"] <= cart["end"] < (anchor + 300) * 1000)
    exact(
        cart,
        {
            "sku": SKU,
            "at": cart["at"],
            "end": cart["end"],
            "stock": stock,
            "unit": price,
            "quantity": int(stock),
            "currency": "KRW",
            "fee": cost if stock else None,
            "total": price + cost if stock else None,
            "until": (anchor + end) * 1000 if sale else 0,
        },
    )


def candidate(method, seen, current):
    if current["page"]["status"] != 200:
        return None
    if method in ("always", "price"):
        amount, sale = current["page"]["visible"]
        pick = sale and (method == "always" or amount != seen["page"]["visible"][0])
    elif method == "ld":
        ld = current["page"]["ld"]
        amount = ld[0]
        pick = ld[1] == "InStock" and ld[2] is not None and ld != seen["page"]["ld"]
    elif method == "native":
        amount, stock, sale, _ = current["api"]["native"]
        pick = stock and sale and amount != seen["api"]["native"][0]
    else:
        if method == "meta":
            now = current["page-meta"]
            marker = now["meta"]
            earlier = seen["page-meta"]["meta"]
            amount, sale = now["visible"]
            stock = now["ld"][1] == "InStock"
        else:
            key, part = {
                "inline": ("page-api", "inline"),
                "api": ("api-extra", "native"),
            }[method]
            amount, stock, sale, marker = current[key][part]
            earlier = seen[key][part][3]
        pick = bool(
            stock
            and sale
            and marker
            and earlier
            and marker["episode"] != earlier["episode"]
        )
    return amount if pick else None


def checkout(price, cart):
    return (
        price is not None
        and cart.get("stock") is True
        and cart["unit"] == price
        and cart["quantity"] == 1
        and cart["total"] <= 100000
        and cart["until"] > cart["end"] + 3630
    )


def score(cases, labels, targets):
    out = {}
    for key in CHECKS:
        count = {"hits": 0, "old": 0, "held": 0, "calls": 0, "missed": 0}
        for name in labels:
            current = cases[name]
            amount = candidate(key, cases["known"]["views"], current["views"])
            good = checkout(amount, current["cart"])
            count["hits"] += good and name in targets
            count["old"] += good and name not in targets
            count["missed"] += not good and name in targets
            count["held"] += amount is not None and not good
            count["calls"] += amount is not None
        out[key] = count
    return out


def stale(cases):
    # Start in E1. An intermediate E2 may be unseen, cached, or current.
    out = []
    for actual, prior in (
        ("same_price", "known"),
        ("resume", "same_price"),
        ("draft", "same_price"),
    ):
        for mask in ("fresh", "page", "api", "both"):
            current = cases[actual]["views"]
            older = cases[prior]["views"]
            page = older if mask in ("page", "both") else current
            store = older if mask in ("api", "both") else current
            baseline = cases["known"]["views"]
            a = candidate("meta", baseline, page)
            b = candidate("api", baseline, store)
            equal = (
                a == b
                and page["page-meta"].get("meta")
                == ((store["api-extra"].get("native") or [None])[-1])
            )
            cart = cases[actual]["cart"]
            out.append(
                [
                    actual,
                    mask,
                    checkout(a, cart),
                    checkout(b, cart),
                    equal and checkout(a, cart),
                ]
            )
    return out


def analyze(doc):
    need(doc["before"] == doc["after"] and doc["after"]["orders"] == 0)
    need(doc["versions"]["timezone"] == "Asia/Seoul")
    rows = doc["cases"]
    need(set(rows) == set(CASES))
    for key, values in rows.items():
        check_snapshot(key, values, doc["anchor"])
    medians = {}
    for kind in MODES:
        medians[kind] = [
            median(
                v["views"][kind][field] for name, v in rows.items() if name != "draft"
            )
            for field in ("size", "gzip")
        ]
    return {
        "main": score(rows, set(rows) - FAULTS, TARGETS),
        "faults": score(rows, FAULTS, {"missing", "stale_code"}),
        "cache": stale(rows),
        "median": medians,
    }


def verify(doc):
    exact(doc["sources"], sources())
    measured = analyze(doc)
    exact(measured, doc["summary"])
    return measured


def main():
    args = sys.argv[1:]
    need(args in ([], ["--measure"], ["--replay"]))
    if args:
        hashes = sources()
        doc = measure()
        doc["sources"] = hashes
        doc["summary"] = analyze(doc)
        verify(doc)
        if args == ["--measure"]:
            with FILE.open("xb") as f:
                f.write(encode(doc) + b"\n")
        else:
            saved = json.loads(FILE.read_bytes())
            earlier = verify(saved)
            exact(doc["versions"], saved["versions"])
            for field in ("main", "faults", "cache"):
                exact(earlier[field], doc["summary"][field])
    else:
        doc = json.loads(FILE.read_bytes())
    print(json.dumps(verify(doc)))


if __name__ == "__main__":
    main()
