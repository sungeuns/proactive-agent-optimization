"""Disposable two-product WooCommerce source. Every call uses a fresh WP-CLI."""

import json
import os
from pathlib import Path

from .lantern_route_shop import need, wp

SKU = ("SKU0000", "SKU0001")
PHP = Path(__file__).with_suffix(".php")


def _call(site, *args):
    need(site.root.parent == Path("/tmp") and site.root.name.startswith("ow-wc-"))
    info = site.root.stat()
    need(info.st_uid == os.getuid() and info.st_mode & 0o777 == 0o700)
    need(site.site == site.root / "wordpress")
    need(site.env["OW_LAB"] == str(site.root) and site.root.resolve() == site.root)
    raw = site.run(
        wp.PHAR, "--skip-packages", "--no-color", "eval-file", PHP, *args, guest=True
    )
    need(0 < len(raw) < 1024)
    doc = json.loads(raw)
    need(type(doc["at"]) is int and doc["at"] > 0)
    need(type(doc["until"]) is int and doc["until"] > 0)
    return doc


def edit(site, totals, unavailable=None):
    """Save both five-second sales and read back prices, stock and expiry (ms)."""
    need(type(totals) in (list, tuple) and len(totals) == 2)
    need(all(type(v) is int and 4000 < v <= 123999 for v in totals))
    need(unavailable is None or (type(unavailable) is str and unavailable in SKU))
    doc = _call(site, "edit", *(str(v) for v in totals), unavailable or "none")
    need(set(doc) == {"at", "items", "until"})
    need(
        doc["items"]
        == {
            sku: [total - 4000, 4000, sku != unavailable]
            for sku, total in zip(SKU, totals, strict=True)
        }
    )
    return doc


def quote(site, sku):
    """Measure one guest estimate from a clean cart, discarding the session."""
    need(type(sku) is str and sku in SKU)
    doc = _call(site, "quote", sku)
    need(
        set(doc)
        == {
            "at",
            "end",
            "sku",
            "stock",
            "unit",
            "fee",
            "total",
            "quantity",
            "currency",
            "until",
        }
    )
    need(type(doc["end"]) is int and doc["end"] >= doc["at"])
    need(doc["sku"] == sku and doc["currency"] == "KRW")
    need(type(doc["unit"]) is int and doc["unit"] > 0 and type(doc["stock"]) is bool)
    need(doc["quantity"] == int(doc["stock"]))
    if doc["stock"]:
        need(doc["fee"] == 4000 and doc["total"] == doc["unit"] + 4000)
    else:
        need(doc["fee"] is None and doc["total"] is None)
    return doc
