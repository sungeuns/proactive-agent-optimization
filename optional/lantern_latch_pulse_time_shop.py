"""Two independent WooCommerce sale deadlines in the disposable local lab."""

import json
import os
from pathlib import Path

from .lantern_latch_pulse_shop import SKU
from .lantern_route_shop import need, wp

__all__ = ("SKU", "edit", "quote")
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


def edit(site, totals, seconds, unavailable=None):
    """Save two sale prices. Return their shared clock base and per-SKU ends in ms."""
    need(type(totals) in (list, tuple) and len(totals) == 2)
    need(all(type(v) is int and 4000 < v < 124000 for v in totals))
    need(type(seconds) in (list, tuple) and len(seconds) == 2)
    need(all(type(v) is int and 2 <= v <= 30 for v in seconds))
    need(unavailable is None or (type(unavailable) is str and unavailable in SKU))
    need(site.root.parent == Path("/tmp") and site.root.name.startswith("ow-wc-"))
    info = site.root.stat()
    need(info.st_uid == os.getuid() and info.st_mode & 0o777 == 0o700)
    need(site.site == site.root / "wordpress")
    need(site.env["OW_LAB"] == str(site.root) and site.root.resolve() == site.root)
    raw = site.run(
        wp.PHAR,
        "--skip-packages",
        "--no-color",
        "eval-file",
        PHP,
        "edit",
        *(str(v) for v in (*totals, *seconds)),
        unavailable or "none",
        guest=True,
    )
    need(0 < len(raw) < 1024)
    doc = json.loads(raw)
    need(type(doc) is dict and set(doc) == {"at", "base", "items", "until"})
    base, at = doc["base"], doc["at"]
    need(type(base) is int and type(at) is int and 0 < base <= at and base % 1000 == 0)
    for key in ("items", "until"):
        need(type(doc[key]) is dict and doc[key].keys() == set(SKU))
    for sku, total, delay in zip(SKU, totals, seconds, strict=True):
        end = doc["until"][sku]
        need(type(end) is int and at < end == base + delay * 1000)
        item = doc["items"][sku]
        need(type(item) is list and len(item) == 3)
        need(type(item[0]) is int and item[0] == total - 4000)
        need(
            type(item[1]) is int and item[1] == 4000 and item[2] is (sku != unavailable)
        )
    return doc
