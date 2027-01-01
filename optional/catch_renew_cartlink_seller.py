"""Recheck a WordPress/WooCommerce detail response and all schedule pairs offline."""

import json
from collections import defaultdict
from hashlib import sha256

from . import catch_renew_cartlink_seller_live as lab

need = lab.need
OUT = lab.ROOT / "results/catch-renew-cartlink-seller.json"
TRACE = OUT.parent / "measured" / OUT.name
PIN = "634b1a035d6f60806ab13ea95d97016150255f76e267ae021b964315170977f9"
ACCESS = "private, no-store, max-age=0"
NS = "offerwatch-cartlink"
ROUTE = "/wc/store/v1/products"
KEYS = [
    "uninstalled",
    "noConstants",
    "noShipping",
    "noIds",
    "otherId",
    "badString",
    "badPair",
    "badShipping",
    "badDuplicate",
    "stringShipping",
    "enabled",
    "other",
    "index",
    "head",
    "cross",
    "viewPrice",
    "viewSold",
    "usd",
    "virtual",
    "tax",
    "stock",
    "resetBackorders",
    "backorders",
    "hidden",
    "protected",
    "private",
    "draft",
    "equal",
    "missingStart",
    "missingEnd",
    "undated",
    "clear",
    "revert",
    "removed",
    "first",
    "before",
    "firstRead",
    "pending",
    "active",
    "short",
    "recheck",
    "cancel",
    "afterCancel",
    "restore",
    "last",
    "edge",
    "late",
    "ended",
]
SENT = {
    "enabled",
    "virtual",
    "resetBackorders",
    "revert",
    "first",
    "before",
    "firstRead",
    "pending",
    "active",
    "short",
    "recheck",
    "restore",
    "last",
}


def same(a, b):
    need(json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True))


def published(start, end, virtual=False):
    return {
        "sku": "CL-01",
        "regular": 120000,
        "sale": 95000,
        "shipping": 0 if virtual else 5000,
        "start": start,
        "end": end,
    }


def added(terms):
    return len(json.dumps({NS: terms}, separators=(",", ":")).encode()) - len(b"{}")


def grid_rows(records, plain):
    """Reconstruct the combinations and check unextended response identity."""
    rows = records["cells"]
    origin = records["origin"]
    need(len(rows) == 100)
    prior = 0
    for i, record in enumerate(rows):
        index, length = divmod(i, 10)
        expected = origin + 60 * index
        start, end, at, done, status, size, old, digest, cache, terms = record
        need(prior <= at <= done < origin * 1000 and status == 200 and cache == ACCESS)
        need(start == expected and end == start + length + 1)
        same(terms, published(start, end))
        need(digest == plain["withoutDigest"] and old == plain["withoutBytes"])
        need(size - old == added(terms))
        prior = done
    return rows


def one_check(rows, lag_ms):
    """Hindsight upper bound with one wake per distinguishable pre-sale response.

    Assume the seller keeps those dates unchanged and the agent knows the test set.
    A check at a start is at least as good as any later check before the next start.
    """
    need(type(lag_ms) is int and lag_ms >= 0)
    by = defaultdict(list)
    announced = 0
    for start, end, _, _, _, _, _, digest, _, terms in rows:
        by[digest].append((start, end))
        announced += int(
            start <= terms["start"] and terms["start"] * 1000 + lag_ms < end * 1000
        )
    best = 0
    for group in by.values():
        best += max(
            sum(a <= wake and wake * 1000 + lag_ms < b * 1000 for a, b in group)
            for wake, _ in group
        )
    return {
        "lagMs": lag_ms,
        "bestSingleCheckWithoutDates": best,
        "fromPublishedStart": announced,
    }


def verify_response(name, event, sample):
    need(event["method"] == ("HEAD" if name == "head" else "GET"))
    if name in ("index", "private", "draft"):
        need(sample is None)
        if name == "index":
            need(
                event["status"] == 200
                and event["items"] == 2
                and event["route"] == ROUTE
            )
        else:
            need(event["recorded"]["status"] == name and event["status"] == 404)
        return
    need(event["route"] == ROUTE + ("/11" if name in ("cross", "other") else "/10"))
    need(event["status"] == 200 and sample["id"] == (11 if name == "other" else 10))
    extra = sample["extensions"]
    if name not in SENT:
        need(extra == {} and event["bytes"] == event["withoutBytes"])
        return
    row = event["recorded"]
    prices = sample["prices"]
    need(row["id"] == sample["id"] == 10 and row["sku"] == sample["sku"] == "CL-01")
    need(row["regular"] == "120000" and row["sale"] == "95000")
    need(0 < row["start"] < row["end"] and event["done"] < row["end"] * 1000)
    need(row["virtual"] is (name == "virtual") and row["tax"] == "none")
    need(
        row["stock"] == "instock"
        and row["backorders"] == "no"
        and row["visibility"] == "visible"
    )
    need(row["status"] == "publish" and row["protected"] is False)
    need(event["cache"] == ACCESS and event["fee"] == 5000)
    same(event["ids"], [10])
    need(
        sample["type"] == "simple"
        and sample["is_purchasable"] is True
        and sample["is_in_stock"] is True
    )
    need(
        all(
            sample[k] is False
            for k in ("has_options", "is_on_backorder", "is_password_protected")
        )
    )
    need(prices["currency_code"] == "KRW" and prices["regular_price"] == "120000")
    same(prices["currency_minor_unit"], 0)
    live = event["at"] >= row["start"] * 1000
    need(
        sample["on_sale"] is live and prices["price"] == ("95000" if live else "120000")
    )
    if live:
        need(prices["sale_price"] == "95000")
    same(extra, {NS: published(row["start"], row["end"], row["virtual"])})
    need(event["bytes"] - event["withoutBytes"] == added(extra[NS]))


def check_transitions(doc):
    ev = doc["events"]
    data = doc["samples"]
    start, end = doc["start"], doc["end"]
    need(end == start + 9)
    need(ev["before"]["done"] < ev["firstRead"]["at"] < start * 1000)
    for label, delta in (
        ("pending", 0),
        ("active", 1),
        ("short", 2),
        ("last", 7),
        ("edge", 8),
        ("late", 9),
    ):
        need(ev[label]["at"] // 1000 == ev[label]["done"] // 1000 == start + delta)
    need(ev["cancel"]["done"] < ev["restore"]["at"] < (end - 1) * 1000)
    for labels, begin, stop in (
        (["first"], start + 120, end + 120),
        (["before", "firstRead", "pending", "active"], start, end),
        (["short", "recheck", "restore", "last"], start, end - 1),
    ):
        for key in labels:
            same(data[key]["extensions"][NS], published(begin, stop))
    for group in (
        ["uninstalled", "noConstants", "enabled", "first", "before", "cancel", "ended"],
        ["pending", "active", "short", "recheck", "last", "edge"],
    ):
        need(len({ev[k]["withoutDigest"] for k in group}) == 1)
    for label in ("cancel", "afterCancel", "edge", "late", "ended"):
        need(ev[label]["cache"] == ACCESS)
    pairs = {}
    for key, expected in {
        "pending": ["120000", "95000"],
        "active": ["95000", "95000"],
        "cancel": ["120000", "120000"],
        "edge": ["95000", "95000"],
        "late": ["95000", "120000"],
        "ended": ["120000", "120000"],
    }.items():
        pair = [ev[key]["recorded"]["displayPrice"], data[key]["prices"]["price"]]
        same(pair, expected)
        pairs[key] = list(map(int, pair))
    need(ev["edge"]["at"] // 1000 == ev["edge"]["recorded"]["end"])
    need(data["edge"]["on_sale"] is True and data["late"]["on_sale"] is False)
    return pairs


def verify(doc):
    same(doc["sources"], lab.sources())
    same(doc["activation"], {"digest": sha256(lab.PLUGIN.read_bytes()).hexdigest()})
    same(doc["packages"], lab.runtime.PACKAGES)
    need(
        doc["version"]["woocommerce"] == "11.4.1"
        and doc["version"]["wordpress"] == "7.2"
    )
    same(doc["final"], {"orders": [], "user": 0})
    ev, data = doc["events"], doc["samples"]
    need(list(ev) == KEYS and set(data) == set(KEYS) - {"index", "private", "draft"})
    prior = 0
    for name, event in ev.items():
        need(prior <= event["at"] <= event["done"])
        prior = event["done"]
        verify_response(name, event, data.get(name))
    same(ev["badPair"]["ids"], [10, True])
    same(ev["badString"]["ids"], ["10"])
    same(ev["badDuplicate"]["ids"], [10, 10])
    same(ev["removed"]["ids"], [])
    same(ev["otherId"]["ids"], [11])
    same(
        [ev[k]["fee"] for k in ("noShipping", "badShipping", "stringShipping")],
        [None, -1, "5000"],
    )
    need(
        ev["noIds"]["ids"] is None
        and ev["noConstants"]["ids"] is ev["noConstants"]["fee"] is None
    )
    need(
        ev["hidden"]["recorded"]["visibility"] == "hidden"
        and ev["protected"]["recorded"]["protected"] is True
    )
    need(
        ev["stock"]["recorded"]["stock"] == "outofstock"
        and ev["tax"]["recorded"]["tax"] == "taxable"
    )
    need(
        data["usd"]["prices"]["currency_code"] == "USD"
        and data["viewPrice"]["prices"]["price"] == "95001"
    )
    need(data["viewSold"]["is_in_stock"] is False)
    for key, enabled in (("backorders", True), ("resetBackorders", False)):
        need(ev[key]["recorded"]["managed"] is enabled)
        need(ev[key]["recorded"]["backorders"] == ("yes" if enabled else "no"))
    for name in ("missingStart", "missingEnd", "undated"):
        need((ev[name]["recorded"]["start"] is None) == (name != "missingEnd"))
        need((ev[name]["recorded"]["end"] is None) == (name != "missingStart"))
    pairs = check_transitions(doc)
    rows = grid_rows(doc["grid"], ev["uninstalled"])
    need(ev["removed"]["done"] <= rows[0][2] and rows[-1][3] <= ev["first"]["at"])
    return {
        "observed": {
            "requests": len(ev) + len(rows),
            "namedRequests": len(ev),
            "eligibleNamed": len(SENT),
            "noTermsNamed": len(ev) - len(SENT),
            "storedAndPublicKRW": pairs,
            "sameProductMatrix": {
                "responses": len(rows),
                "uniquePlainBodies": len({r[7] for r in rows}),
                "uniqueSaleWindows": len(
                    {(r[-1]["start"], r[-1]["end"]) for r in rows}
                ),
                "bytesBefore": rows[0][6],
                "bytesAfter": rows[0][5],
                "bytesAdded": rows[0][5] - rows[0][6],
            },
        },
        "modeledOneFollowUp": [
            one_check(rows, ms) for ms in (0, 350, 1000, 1100, 2500, 5000, 10000)
        ],
    }


def study():
    raw = TRACE.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return {"traceSha256": PIN, **verify(json.loads(raw))}


def check():
    d = study()
    same(d, json.loads(OUT.read_bytes()))
    return d


if __name__ == "__main__":
    result = check()
    print(
        "CartLink seller",
        result["observed"]["sameProductMatrix"],
        result["modeledOneFollowUp"][1],
    )
