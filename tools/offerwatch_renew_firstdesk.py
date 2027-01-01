"""Read native WooCommerce public product arrays. Retain only verified identity and terms."""

import json
import re
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

from . import offerwatch_renew_firststock_public as public

need, number = public.need, public.number
label = public.app.base.label
MAX = 4194304
MAX_TOTAL = 4 * MAX
SKU = re.compile("[A-Za-z0-9_-]{1,48}")


def native(raw):
    need(type(raw) is bytes and 0 < len(raw) <= MAX)
    items = public.catalog.single.loads(raw.decode("utf-8-sig"))
    need(type(items) is list and len(items) <= 1000)
    return items


def identity(item):
    return number(item["id"], 2**31), label(item["sku"])


def amount(item):
    need(item["type"] == "simple" and item["has_options"] is False)
    need(item["is_purchasable"] is True and item["is_password_protected"] is False)
    need(item["is_on_backorder"] is False and type(item["is_in_stock"]) is bool)
    fields = item["prices"]
    need(
        fields["currency_code"] == "KRW"
        and number(fields["currency_minor_unit"], 1, 0) == 0
    )
    price = fields["price"]
    need(type(price) is str and re.fullmatch("[1-9][0-9]{0,8}", price))
    return int(price) if item["is_in_stock"] else None


def reduce_items(items):
    need(type(items) is list and len(items) <= 1000)
    ids = Counter()
    skus = Counter()
    for row in items:
        if type(row) is dict:
            if type(row.get("id")) is int:
                ids[row["id"]] += 1
            if type(row.get("sku")) is str:
                skus[row["sku"]] += 1
    selected = {}
    for row in items:
        try:
            i, sku = identity(row)
            if ids[i] == skus[sku] == 1:
                selected[sku] = (i, amount(row))
        except (ValueError, KeyError, TypeError):
            continue
    return dict(sorted(selected.items()))


def observed(entry, fee, roster):
    result = {}
    for sku, i in roster.items():
        if sku not in entry or entry[sku][0] != i:
            result[sku] = ["unknown", None, None]
        else:
            p = entry[sku][1]
            result[sku] = ["in", p, fee] if p is not None else ["out", None, None]
    return result


def project(old, shop, items, fee, at, until, observed_ms):
    """Stable initial cohort. Identical rereads update local freshness only."""
    label(shop)
    number(fee, 10**9, 0)
    need(
        number(at, 4102444801) * 1000
        <= number(observed_ms, 10**13)
        < number(until, 4102444801) * 1000
    )
    entries = reduce_items(items)
    if old is None:
        roster = {sku: v[0] for sku, v in entries.items()}
        need(roster)
        seq = 1
        previous = {}
    else:
        need(old["page"]["shop"] == shop and old["seen"] <= observed_ms)
        need(old["page"]["edition"][1] <= at)
        roster = old["ids"]
        seq = old["page"]["edition"][0] + 1
        previous = {h["sku"]: h for h in old["page"]["items"]}
    states = observed(entries, fee, roster)
    if old and all(
        (h["stock"], h["now"][2:]) == (states[k][0], states[k][1:] + [until])
        for k, h in previous.items()
    ):
        return old | {"seen": observed_ms}
    need(seq <= 128)
    result = []
    for sku, (state, price, shipping) in states.items():
        events = previous[sku]["events"][:] if sku in previous else []
        total = price + shipping if price is not None else None
        if not events or events[-1][1:] != [state, total]:
            events.append([seq, state, total])
        result.append(
            {
                "sku": sku,
                "currency": "KRW",
                "now": [seq, at, price, shipping, until],
                "stock": state,
                "events": events,
            }
        )
    return {
        "ids": roster,
        "page": public.catalog_page(shop, result),
        "seen": observed_ms,
    }


def read_db(db):
    db.execute(
        "CREATE TABLE IF NOT EXISTS desk (id INTEGER PRIMARY KEY CHECK(id=1), state TEXT NOT NULL)"
    )
    row = db.execute("SELECT state FROM desk WHERE id=1").fetchone()
    return public.catalog.single.loads(row[0]) if row else None


def ingest(path, shop, items, fee, at, until, observed_ms, source="file"):
    need(path and str(path) != ":memory:")
    with closing(sqlite3.connect(path, timeout=2)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        old = read_db(db)
        need(not old or old["source"] == source)
        state = project(old, shop, items, fee, at, until, observed_ms) | {
            "source": source
        }
        db.execute(
            "INSERT OR REPLACE INTO desk VALUES(1,?)",
            (json.dumps(state, separators=(",", ":")),),
        )
        return state


def stored(path):
    need(Path(path).is_file())
    with closing(sqlite3.connect(path, timeout=2)) as db:
        result = read_db(db)
        need(result is not None)
        return result


def binding(state):
    return [state["page"]["shop"], list(state["ids"].items())]


def select(anchor, state, sku, limit, intent, mode, now_ms):
    need(binding(anchor) == binding(state))
    need(state["seen"] <= now_ms and anchor["seen"] <= state["seen"])
    first = next(h for h in anchor["page"]["items"] if h["sku"] == sku)
    need(first["stock"] == "in")
    doc = state["page"]
    shop, version, current = public.parse(public.text(doc, mode), mode)
    need(shop == anchor["page"]["shop"] and version >= anchor["page"]["edition"])
    if sku not in current:
        return None
    return public.decide(current[sku], first["now"] + ["in"], limit, intent, now_ms)


def compare(snapshots, fee, until, at, limit, intent, delay=0):
    """Chronological arrays with explicit observation times. Simulated eligibility only."""
    need(len(snapshots) == len(at) and 1 <= len(at) <= 128)
    number(delay, 4102444801, 0)
    number(limit, 2 * 10**9)
    need(intent in public.INTENT)
    state = None
    for i, (items, t) in enumerate(zip(snapshots, at, strict=True)):
        state = project(state, "trial", items, fee, t, until, t * 1000)
        if i == 0:
            first = state
    t = (at[-1] + delay) * 1000
    result = {}
    for mode in ("price", "html", "proof"):
        body = public.text(state["page"], mode)
        proof = public.parse(body, mode)[2]
        choice = {}
        for h in first["page"]["items"]:
            if h["stock"] == "in":
                sku = h["sku"]
                reason = public.decide(proof[sku], h["now"] + ["in"], limit, intent, t)
                if reason:
                    choice[sku] = reason
        result[mode] = {"candidates": choice, "bytes": len(body.encode())}
    need(result["html"]["candidates"] == result["proof"]["candidates"])
    return {
        "products": len(first["ids"]),
        "observations": len(at),
        "editions": state["page"]["edition"][0],
        "modes": result,
    }
