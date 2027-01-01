"""Offline audit of the two nine-stage Woo runs and first confirmed events."""

import csv
import io
import json

from tools.offerwatch_renew_choice_woo import convert

from .catch_renew_choice_capture import OUT as ARCHIVE
from .catch_renew_choice_capture import sources
from .catch_renew_crossing_woo import SHIPPING, audit_trace, validate_install
from .catch_renew_shelfstart_woo import (
    HEADERS,
    HELD,
    IDS,
    OUT,
    SKU,
    ZONE,
    check,
    digest,
    same,
)

PIN = "0df9149a201874e11d5223eb26848f7d0c75d29edf60a558e42c35635bcf35ba"
# Independent transcription of the frozen plan in thousands of KRW, A through H.
UNITS = (
    (96, 96, 96, 96, 97, 96, 96, 96),
    (97, 95, 97, 97, 96, 97, 97, 97),
    (96, 95, 95, 95, 95, 95, 96, 95),
    (96, 95, 95, 95, 95, 95, 96, 95),
    (95, 96, 96, 96, 97, 96, 96, 97),
    (96, 96, 96, 97, 97, 96, 97, 95),
    (97, 96, 96, 96, 96, 96, 96, 95),
    (95, 95, 95, 95, 95, 95, 96, 95),
    (96, 96, 96, 96, 97, 96, 96, 96),
)
# At cap 100,000 and minimum saving 1,000. H revoked after index 1.
# C/F first confirm at 3. D loses continuity at 1, then crosses at 6 or 7.
FIRST = {
    "04524": {
        "save": {1: "BE", 2: "D", 3: "CF", 4: "A"},
        "return": {1: "E", 2: "AG", 3: "CF", 6: "D"},
    },
    "63122": {
        "save": {1: "B", 2: "DE", 3: "CF", 4: "A"},
        "return": {1: "B", 2: "E", 3: "CF", 4: "A", 7: "D"},
    },
}


def expected_bill(i, sku, unit, shipping):
    if i == 1 and sku == "OW-D":
        return {"status": 400, "error": OUT}
    if i == 2 and sku == "OW-C":
        return {"status": 400, "error": HELD}
    fee = int(i == 2 and sku == "OW-F")
    return {
        "status": 201,
        "unit": unit,
        "shipping": shipping,
        "fee": fee,
        "total": unit + shipping + fee,
    }


def audit_stage(stage, i, prior, order, metrics):
    state, export, public = (stage[k] for k in ("state", "export", "public"))
    times = [d["at"] for d in (state, export, public)]
    check(
        all(type(t) is int for t in times) and prior < times[0] < times[1] < times[2],
        "state, export and public chronology",
    )
    same(state["counts"], [2, 2, int(i == 2)], "inventory holds")
    same(public["rates"], SHIPPING, "shipping rates")
    same(
        public["held"],
        {k: int(i == 2 and k == "OW-C") for k in SKU},
        "reservations",
    )
    raw = export["csv"].encode()
    check(raw.startswith(b"\xef\xbb\xbf"), "CSV BOM")
    same(export["bytes"], len(raw), "CSV size")
    same(export["sha256"], digest(raw), "CSV hash")
    rows = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    same(next(rows, []), HEADERS, "CSV headers")
    items = {}
    for sku, thousands, row in zip(SKU, UNITS[i], rows, strict=True):
        stock = not (i == 1 and sku == "OW-D")
        unit = 1000 * thousands
        items[sku] = [IDS[sku], unit, stock, True]
        flag = str(int(stock))
        same(
            row,
            [
                str(IDS[sku]),
                "simple",
                sku,
                "1",
                "visible",
                "",
                "",
                "none",
                flag,
                flag,
                "0",
                str(unit),
                "120000",
                "",
                "",
            ],
            "CSV product",
        )
    same(public["items"], items, "public products")
    quotes = stage["quotes"]
    same(list(quotes), ZONE[::order], "zone order")
    elapsed = 0
    for zone, group in quotes.items():
        same(list(group), SKU[::order], "quote order")
        for sku, row in group.items():
            check(set(row) == {"arm", "ns", "trace", "bill"}, "quote fields")
            same(row["arm"], "one", "route")
            expected = expected_bill(i, sku, items[sku][1], SHIPPING[zone])
            same(row["bill"], expected, "cart bill")
            timing = audit_trace(row, [["POST", "lab-quote", 200]], 0, metrics)
            elapsed += timing["elapsed"]
    # Serial quotes must fit between this public reading and the next change.
    return public["at"] + elapsed // 1_000_000


def session(shop, zone, stages):
    exports = (
        (s["export"]["at"], s["public"]["rates"][zone], s["export"]["csv"].encode())
        for s in stages
    )
    snapshots = convert(shop, zone, exports)
    bills = []
    for page, stage in zip(snapshots, stages, strict=True):
        products = stage["public"]["items"]
        expected = [
            {
                "sku": sku,
                "price": products[sku][1] + SHIPPING[zone],
                "available": products[sku][2],
            }
            for sku in SKU
        ]
        same(
            page,
            {
                "shop": shop,
                "zone": zone,
                "at": stage["export"]["at"],
                "items": expected,
            },
            "normalized CSV",
        )
        bills.append({sku: stage["quotes"][zone][sku]["bill"] for sku in SKU})
    oracle = {
        goal: [["OW-" + key for key in events.get(i, "")] for i in range(len(UNITS))]
        for goal, events in FIRST[zone].items()
    }
    return {
        "shop": shop,
        "zone": zone,
        "snapshots": snapshots,
        "bills": bills,
        "oracle": oracle,
    }


def audit(doc):
    same(doc["sources"], sources(), "lab plan or source changed")
    check(len(doc["runs"]) == 2, "expected two stores")
    results = []
    prior = 0
    for n, run in enumerate(doc["runs"], 1):
        validate_install(run)
        check(
            type(run["change"]["at"]) is int
            and type(run["public"]["at"]) is int
            and prior < run["change"]["at"] < run["public"]["at"],
            "store chronology",
        )
        prior = run["public"]["at"]
        stages = run["stages"]
        check(len(stages) == len(UNITS), "stage count")
        metrics = iter(run["metrics"])
        for i, stage in enumerate(stages):
            prior = audit_stage(stage, i, prior, 1 if n == 1 else -1, metrics)
        check(not list(metrics), "extra quote metrics")
        results.extend(session(f"demo{n}", z, stages) for z in ZONE)
    return results


def sessions():
    raw = ARCHIVE.read_bytes()
    check(digest(raw) == PIN, "Woo archive changed")
    return audit(json.loads(raw))
