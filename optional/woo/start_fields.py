"""Measure advance sale-time visibility on fixed WooCommerce fixtures, in isolation."""

import argparse
import csv
import io
import json
import re
import xml.etree.ElementTree as ET
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from tools.woo_dates import HEADER, Invalid, canonical

from .dates import ZONES, utc

OUT = Path(__file__).resolve().parents[2] / "results/woo-start-fields.json"
STAGES = ("planned", "moved", "removed", "active")
FIRST = {"UTC": "2032-11-07T05:07:13Z", "BED-QUEEN": "2032-10-31T00:07:13Z"}
PRICES = {"UTC": (150000, 100000), "BED-QUEEN": (120000, 90000)}
SOURCES = ("html", "ld", "store")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def truth(sku, stage):
    if stage == "removed":
        return [None, None]
    if stage == "active":
        return ["2026-01-07T15:04:13Z", "2033-03-01T14:35:29Z"]
    require(stage in STAGES, "Invalid stage")
    base = utc(FIRST[sku]) + timedelta(hours=int(stage == "moved"))
    return [
        (base + timedelta(seconds=s)).strftime("%Y-%m-%dT%H:%M:%SZ") for s in (0, 1234)
    ]


def csv_projection(text):
    reader = csv.reader(
        io.StringIO(text.removeprefix("\ufeff"), newline=""), strict=True
    )
    require(tuple(next(reader, [])) == HEADER, "Unexpected column selection")
    rows = list(reader)
    require(len(rows) == 5 and all(len(r) == 3 for r in rows), "Unexpected row count")
    items = {sku: [a, b] for sku, a, b in rows}
    require(items.keys() == FIRST.keys() | {"BED", "BED-KING", "BED-SINGLE"}, "Bad SKU")
    require(
        all(items[s] == ["", ""] for s in items if s not in FIRST),
        "Unexpected dates on control",
    )
    return items


def convert(pair, zone, pad):
    """Freeze the two-digit-hour control even if the public validator later expands."""
    if pad:
        pair = [re.sub(r" ([0-9]):", r" 0\1:", d) for d in pair]
    if not all(re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", d) for d in pair):
        return None
    try:
        return [canonical(d, zone)[0] for d in pair]
    except Invalid:
        return None


def seller(row, actual_csv, expected, zone):
    require(row["stored"] == expected, "Unexpected saved time")
    require(
        [t + "Z" if t else None for t in row["gmt"]] == expected,
        "Private REST GMT mismatch",
    )
    wall = [utc(t).astimezone(zone) if t else None for t in expected]
    require(
        row["local"] == [t.strftime("%Y-%m-%dT%H:%M:%S") if t else None for t in wall],
        "Private REST local mismatch",
    )
    require(
        actual_csv
        == [t.strftime(f"%Y-%m-%d {t.hour}:%M:%S") if t else "" for t in wall],
        "Unexpected exporter behavior",
    )
    return {
        "saved_utc": expected,
        "rest_local": row["local"],
        "rest_gmt": row["gmt"],
        "native_csv": actual_csv,
        "canonical": convert(actual_csv, zone, False) if wall[0] else None,
        "padded": convert(actual_csv, zone, True) if wall[0] else None,
    }


def contains_start(value, first, zone):
    """Search the controlled response for the expected time in common formats."""
    t = utc(first)
    blob = json.dumps(value, ensure_ascii=False)
    needles = [str(int(t.timestamp()))]
    for stamp in (t, t.astimezone(zone)):
        needles.extend(
            (
                stamp.strftime("%Y-%m-%dT%H:%M:%S"),
                stamp.strftime("%Y-%m-%d %H:%M:%S"),
                stamp.strftime(f"%Y-%m-%d {stamp.hour}:%M:%S"),
                stamp.strftime("%d %b %Y %H:%M:%S"),
            )
        )
    return any(n in blob for n in needles)


def buyer(sku, stage, raw, previous, cart, zone):
    active = stage == "active"
    current = PRICES[sku][int(active)]
    schedule = truth(sku, stage)
    require(raw["owner_status"] == 401, "Expected guest denial")
    doc, api = raw["ld"], raw["store"]
    require(doc["sku"] == api["sku"] == sku, "Wrong guest target")
    (offer,) = doc["offers"]
    prices = api["prices"]
    require(
        offer["@type"] == "Offer"
        and int(offer["price"]) == current
        and prices["currency_code"] == "KRW"
        and int(prices["price"]) == int(prices["sale_price"]) == current
        and api["on_sale"] is active
        and f"{current:,}" in raw["html"],
        "Guest surfaces disagree",
    )
    require(
        cart["status"] == "ready"
        and cart["sku"] == sku
        and cart["count"] == 1
        and cart["total"] == current + (15000 if current < 100000 else 0)
        and cart["discount"] == 0
        and cart["tax"] == 0,
        "Unexpected guest quote",
    )
    starts = []
    for channel in SOURCES:
        if schedule[0] and contains_start(raw[channel], schedule[0], zone):
            starts.append(channel)
    require(starts == (["ld"] if active else []), "Timing exposure changed")
    stamps = [offer.get("validFrom"), offer.get("validThrough")]
    expected = [
        utc(t).astimezone(zone).isoformat() if active else None for t in schedule
    ]
    require(stamps == expected, "Unexpected JSON-LD boundaries")
    require(re.fullmatch(r"\d{4}-\d{2}-\d{2}", offer["priceValidUntil"]), "Missing day")
    return {
        "current": current,
        "store_sale_price": int(prices["sale_price"]),
        "store_on_sale": api["on_sale"],
        "guest_cart": cart["total"],
        "guest_wc_v3_status": raw["owner_status"],
        "jsonld_offer_bounds": stamps,
        "jsonld_price_valid_until_day_only": True,
        "expected_start_found": starts if schedule[0] else None,
        "unchanged_since_planned": [s for s in SOURCES if raw[s] == previous[s]]
        if previous
        else None,
    }


def measure(ask, zone):
    ids = ask("seed", items=[{"sku": "UTC", "price": 150000}])["ids"]
    versions = ask("versions")
    require(
        (versions["wordpress"], versions["woocommerce"], versions["timezone"])
        == ("7.2", "11.4.1", zone),
        "Wrong environment",
    )
    stages, initial = {}, {}
    tz = ZoneInfo(zone)
    for stage in STAGES:
        require(
            ask("start_fields", op="set", stage=stage) == {"saved": True},
            "Test setup failed",
        )
        raw = ask("start_fields", op="guest")
        owner = ask("start_fields", op="owner")
        exported = csv_projection(owner["csv"])
        feed = ask("native_feed", op="read", scope="head", kind="rss2")
        titles = sorted(
            i.findtext("title")
            for i in ET.fromstring(feed["body"]).findall("channel/item")
        )
        require(titles == ["Example UTC", "Example options"], "Check product feed")
        rows = {}
        for sku in FIRST:
            start = truth(sku, stage)[0]
            if start:
                require(
                    not contains_start(feed["body"], start, tz), "Unexpected RSS time"
                )
            cart = ask("rest", id=ids[sku])
            rows[sku] = {
                "seller": seller(owner[sku], exported[sku], truth(sku, stage), tz),
                "guest": buyer(sku, stage, raw[sku], initial.get(sku), cart, tz),
            }
        if stage == "planned":
            initial = raw
        stages[stage] = {
            "items": rows,
            "rss_products": len(titles),
            "rss_expected_starts": 0 if stage != "removed" else None,
        }
    require(ask("orders") == {"count": 0}, "Unexpected order")
    return stages


def summarize(data):
    require(data.keys() == set(ZONES), "Incomplete stores")
    pre, active, cleared, pairs = [], [], [], []
    for stages in data.values():
        require(stages.keys() == set(STAGES), "Missing stage")
        for sku in FIRST:
            a, b, c, d = (stages[s]["items"][sku] for s in STAGES)
            pre.extend((a, b))
            active.append(d)
            cleared.append(c)
            pairs.append((a, b))
    return {
        "future_observations": len(pre),
        "guest_future_starts": {
            s: sum(s in r["guest"]["expected_start_found"] for r in pre)
            for s in SOURCES
        },
        "moved_same_body": {
            s: sum(s in r["guest"]["unchanged_since_planned"] for _, r in pairs)
            for s in SOURCES
        },
        "removed_same_body": {
            s: sum(s in r["guest"]["unchanged_since_planned"] for r in cleared)
            for s in SOURCES
        },
        "active_jsonld_start": sum(
            "ld" in r["guest"]["expected_start_found"] for r in active
        ),
        "wc_v3_gmt_matches": sum(
            [t + "Z" for t in r["seller"]["rest_gmt"]] == r["seller"]["saved_utc"]
            for r in pre
        ),
        "csv_as_is_matches": sum(
            r["seller"]["canonical"] == r["seller"]["saved_utc"] for r in pre
        ),
        "csv_padded_matches": sum(
            r["seller"]["padded"] == r["seller"]["saved_utc"] for r in pre
        ),
        "csv_collision_pairs": sum(
            a["seller"]["native_csv"] == b["seller"]["native_csv"] for a, b in pairs
        ),
        "guest_quotes": len(pre) + len(active) + len(cleared),
        "denied_private": sum(
            r["guest"]["guest_wc_v3_status"] == 401 for r in pre + active + cleared
        ),
    }


def run():
    from .runtime import store

    panel = {}
    for zone in ZONES:
        with store(zone, bytecode=True) as ask:
            panel[zone] = measure(ask, zone)
            print(zone, "ok", flush=True)
    return {
        "woocommerce": "11.4.1",
        "wordpress": "7.2",
        "panel": panel,
        "summary": summarize(panel),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = run()
    print(json.dumps(data["summary"], indent=2))
    if args.check:
        if data != json.loads(OUT.read_bytes()):
            raise SystemExit("Rehearsal has changed")
    else:
        OUT.write_text(
            json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf8"
        )
