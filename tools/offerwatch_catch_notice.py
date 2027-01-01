"""Offline, host-initiated comparison of an approved WooCommerce product list."""

import json

from tools import offerwatch_catch_batch as batch
from tools import offerwatch_catch_gap_catalog as catalog
from tools import offerwatch_catch_window as w

need = w.need


def scope(approved):
    need(type(approved) is dict)
    names = catalog.scope(list(approved))
    ids = {w.num(i, 1, 2**53 - 1) for i in approved.values()}
    need("0" not in names and len(ids) == len(names))
    return names


def path(approved):
    return catalog.path(scope(approved)) + "%2Cextensions.offerwatch_notice"


def snapshot(approved, raw):
    """An absent product never inherits a previous price or date."""
    names = scope(approved)
    eligible = catalog.normalize(raw, names)
    rows = {r["sku"]: r for r in json.loads(raw)}
    for name, row in rows.items():
        need(row["id"] == approved[name])
    items = {}
    for product in eligible:
        name = product["sku"]
        more = rows[name].get("extensions", {})
        if more == []:
            more = {}
        need(type(more) is dict)
        dates = more.get("offerwatch_notice", {})
        item = {
            "sku": name,
            "unit": product["unit"],
            "status": "no_time" if product["on_sale"] else "no_discount",
        }
        if dates not in ({}, []):
            w.fields(dates, "start", "end")
            a, b = (w.num(dates[k], 1, w.MAX // 1000) * 1000 for k in ("start", "end"))
            need(product["on_sale"] and a < b)
            item.update(status="timed", start_ms=a, end_ms=b)
        items[name] = item
    return items


def review(
    *, approved, products, entries, requested_ms, observed_ms, now_ms, consent, fresh
):
    """Host supplies the identity, current consent, origin freshness and checkout records.
    Output only compares inputs. No cache hit, issue time or message can establish freshness.
    """
    need(consent is True and fresh is True)
    need(w.num(requested_ms) <= w.num(observed_ms) <= w.num(now_ms))
    items = snapshot(approved, w.encode(products).encode())
    need(type(entries) is dict and set(entries) == set(approved))
    out = {}
    for sku, event in sorted(entries.items()):
        w.fields(event, "bill", "verified", "guard")
        bill = event["bill"]
        need(bill["sku"] == sku)
        if w.num(bill["checked_ms"]) > requested_ms:
            out[sku] = {"status": "stale"}
        elif sku not in items:
            out[sku] = {"status": "unavailable"}
        elif (
            event["guard"]["status"] != "current"
            or event["verified"]["status"] != "verified"
        ):
            out[sku] = {"status": "hold"}
        else:
            out[sku] = batch.compare(
                items[sku], **event, observed_ms=observed_ms, now_ms=now_ms
            )
    return out
