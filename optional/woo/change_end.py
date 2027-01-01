"""Observe real sale-end edits and delayed jobs in two disposable WooCommerce stores."""

import argparse
import json
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .native_feed import ATOM
from .runtime import ROOT, store
from .start_fields import contains_start, require

OUT = ROOT / "results/change-end-woo.json"
AUDIT = ROOT / "results/change-end-woo-prices.json"
ZONES = ("UTC", "Asia/Seoul")
SKUS = ("END-EXTEND", "END-SHORTEN", "END-KEEP", "END-CANCEL", "END-HIGH")
SHIFTS = dict(zip(SKUS, (15, -15, 0, None, 15), strict=True))
PHASES = {
    # Command, earliest second relative to old cutoff, exclusive upper bound.
    "initial": ("open", -45, -15),
    "corrected": ("revise", -45, -15),
    "short_before_tick": (None, -14, 0),
    "short_after_tick": ("tick", -14, 0),
    "old_before_tick": (None, 1, 15),
    "old_after_tick": ("tick", 1, 15),
    "extended_before_tick": (None, 16, 75),
    "extended_after_tick": ("tick", 16, 75),
    "next_campaign": ("again", 16, 75),
}
CHANNELS = ("html", "ld", "store", "rss2", "atom")
LIMIT = 100000


def stamp(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def epoch(value):
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(t.utcoffset() is not None, "Time without offset")
    return int(t.timestamp())


def entries(feed, kind):
    require(feed["status"] == 200, "No product feed")
    root = ET.fromstring(feed["body"])
    atom = kind == "atom"
    items = root.findall(ATOM + "entry" if atom else "channel/item")
    result = {}
    for pid, item in zip(feed["ids"], items, strict=True):
        title = item.findtext(ATOM + "title" if atom else "title")
        if not title.startswith("Example END-"):
            continue
        sku = title.removeprefix("Example ")
        require(sku not in result, "Duplicate feed item")
        result[sku] = (pid, ET.tostring(item, encoding="unicode").strip())
    require(set(result) == set(SKUS), "Unexpected feed cohort")
    return result


def item(sku, raw, cart, feeds, zone, baseline):
    page, api = raw["ld"], raw["store"]
    require(
        page["sku"] == api["sku"] == cart["sku"] == sku
        and raw["id"] == api["id"]
        and all(f[sku][0] == raw["id"] for f in feeds.values()),
        "Identity mismatch",
    )
    require(
        cart["status"] == "ready"
        and cart["count"] == 1
        and cart["coupon_applied"] is True
        and cart["currency"] == "KRW"
        and cart["shipping"] == cart["tax"] == cart["decimals"] == 0
        and cart["discount"] == 10000
        and type(cart["total"]) is int,
        "Unverified KRW quote",
    )
    (offer,) = page["offers"]
    require(
        offer["@type"] == "Offer"
        and offer["priceCurrency"] == api["prices"]["currency_code"] == "KRW",
        "Unexpected offer",
    )
    html = raw["html"]
    amounts = [
        int(n.replace(",", "")) for n in re.findall(r"<bdi>(\d{1,3}(?:,\d{3})+)<", html)
    ]
    require(bool(amounts), "Missing visible price")
    result = {
        "id": raw["id"],
        "stored": raw["stored"],
        "scheduled": raw["scheduled"],
        "html_prices": amounts,
        "ld_bounds": [offer.get("validFrom"), offer.get("validThrough")],
        "ld_day": offer.get("priceValidUntil"),
        "ld_price": int(offer["price"]),
        "store_price": int(api["prices"]["price"]),
        "store_on_sale": api["on_sale"],
        "cart_krw": cart["total"],
    }
    if "price_audit" in raw:
        result["price_audit"] = raw["price_audit"]
    if baseline is not None:
        # Raw sources remain in memory, the report records only paired comparisons.
        body = {k: raw[k] for k in ("html", "ld", "store")} | {
            k: f[sku][1] for k, f in feeds.items()
        }
        result["changed"] = [k for k in CHANNELS if body[k] != baseline[k]]
        end = raw["stored"][1]
        result["end_seen"] = [
            k for k in CHANNELS if end and contains_start(body[k], end, zone)
        ]
    return result


def sample(ask, pool, ids, price_audit):
    query = pool.submit(ask, "change_end", op="read", price_audit=price_audit)
    sources = {
        kind: pool.submit(ask, "native_feed", op="read", kind=kind, scope="head")
        for kind in ("rss2", "atom")
    }
    carts = {
        sku: pool.submit(ask, "rest", id=ids[sku], coupon="save10", postcode="04524")
        for sku in SKUS
    }
    return (
        query.result(),
        {k: entries(q.result(), k) for k, q in sources.items()},
        {k: q.result() for k, q in carts.items()},
    )


def trial(ask, observe=None, *, price_audit=False):
    """One fresh store. Optional observer(phase, old_epoch, raw_by_sku, carts)."""
    versions = ask("versions")
    zone = ZoneInfo(versions["timezone"])
    items = [{"sku": s, "price": 150000} for s in (*SKUS, "UTC")]
    ids = ask("seed", items=items, before_coupon=True)["ids"]
    baseline, stages = {}, {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        old = int(time.time()) + 40
        for phase, (op, lo, hi) in PHASES.items():
            time.sleep(max(0, old + lo - time.time()))
            begin = time.time_ns() // 1_000_000
            hooks = ask("change_end", op=op, old=old) if op else None
            raw, feeds, carts = sample(ask, pool, ids, price_audit)
            complete = time.time_ns() // 1_000_000
            require(
                (old + lo) * 1000 <= begin <= complete < (old + hi) * 1000,
                f"Missed the {phase} clock window",
            )
            readings = {}
            for sku in SKUS:
                readings[sku] = item(
                    sku,
                    raw[sku],
                    carts[sku],
                    feeds,
                    zone,
                    baseline.get(sku) if phase == "corrected" else None,
                )
                if phase == "initial":
                    baseline[sku] = raw[sku] | {k: f[sku][1] for k, f in feeds.items()}
            stages[phase] = {
                "started_ms": begin - old * 1000,
                "completed_ms": complete - old * 1000,
                "hooks": hooks,
                "items": readings,
            }
            if observe:
                observe(phase, old, raw, carts)
    return {
        "versions": versions,
        "old": old,
        "stages": stages,
        "orders": ask("orders")["count"],
    }


def active(bounds, at):
    """Treat end as exclusive. The measurement skips the exact boundary second."""
    start, end = bounds
    return bool(start and end and epoch(start) <= at < epoch(end))


def score(report):
    """Use observed seller times and the *same* guest basket for every reader."""
    old = report["old"]
    stages = report["stages"]
    require(
        report["orders"] == 0
        and stages.keys() == PHASES.keys()
        and all(set(s["items"]) == set(SKUS) for s in stages.values()),
        "Incomplete store",
    )
    initial_items = stages["initial"]["items"]
    require(
        len({r["id"] for r in initial_items.values()}) == len(SKUS), "Duplicate product"
    )
    for sku, offset in SHIFTS.items():
        begin, end = initial_items[sku]["stored"]
        require([begin, end] == [stamp(old - 90), stamp(old)], "Wrong initial dates")
        expected = [None, None] if offset is None else [begin, stamp(old + offset)]
        require(
            stages["corrected"]["items"][sku]["stored"] == expected,
            "Requested correction not saved",
        )
    rows = []
    prior = -45000
    for phase, (op, lo, hi) in PHASES.items():
        stage = stages[phase]
        begin, done = stage["started_ms"], stage["completed_ms"]
        require(
            max(prior, lo * 1000) <= begin <= done < hi * 1000
            and (stage["hooks"] is None) == (op is None),
            "Incomplete or out-of-window readings",
        )
        prior = done
        at = old + done // 1000
        for sku, reading in stage["items"].items():
            first = initial_items[sku]
            initial = first["stored"]
            require(reading["id"] == first["id"], "Changed item")
            require(
                type(reading["cart_krw"]) is int
                and reading["cart_krw"] > 0
                and type(reading["store_on_sale"]) is bool,
                "Missing quote or sale flag",
            )
            adjusted = stages["corrected"]["items"][sku]["stored"]
            if phase == "initial":
                current = initial
            elif phase == "next_campaign" and sku == "END-EXTEND":
                current = reading["stored"]
                require(
                    epoch(current[0]) > epoch(adjusted[1]) and active(current, at),
                    "Expected a distinct later campaign",
                )
            else:
                current = adjusted
            # Ground truth comes from the original saved correction even if the
            # scheduled task already cleared all sale fields at observation time.
            ongoing = active(current, at)
            low = reading["cart_krw"] <= LIMIT
            rows.append(
                {
                    "sku": sku,
                    "phase": phase,
                    "valid": ongoing and low,
                    "basket_only": low,
                    "initial_end_and_basket": active(initial, at) and low,
                    "fresh_ld_and_basket": active(reading["ld_bounds"], at) and low,
                    "store_flag_and_basket": reading["store_on_sale"] and low,
                }
            )
    return rows


def matrix(rows, field):
    return {
        "correct_positive": sum(r[field] and r["valid"] for r in rows),
        "missed": sum(not r[field] and r["valid"] for r in rows),
        "incorrect_positive": sum(r[field] and not r["valid"] for r in rows),
        "correct_negative": sum(not r[field] and not r["valid"] for r in rows),
    }


def summarize(stores):
    require(set(stores) == set(ZONES), "Incomplete pair")
    rows, changes, saves, props = [], [], [], []
    for zone, report in stores.items():
        version = report["versions"]
        require(
            (version["wordpress"], version["woocommerce"], version["timezone"])
            == ("7.2", "11.4.1", zone),
            "Unexpected store",
        )
        rows.extend(score(report))
        corrected = report["stages"]["corrected"]
        for sku, shift in SHIFTS.items():
            if not shift:
                continue
            item = corrected["items"][sku]
            hooks = corrected["hooks"]
            changes.append(item)
            saves.append(hooks["update_product"].get(sku) == [item["stored"]])
            props.append(
                any("date_on_sale_to" in p for p in hooks["updated_props"].get(sku, []))
            )
    return {
        "guest_carts": len(rows),
        "valid_observations": sum(r["valid"] for r in rows),
        "time_only_edits": len(changes),
        "save_hook_matches_seller": sum(saves),
        "changed_prop_names_end": sum(props),
        "body_changed": {k: sum(k in x["changed"] for x in changes) for k in CHANNELS},
        "end_seen": {k: sum(k in x["end_seen"] for x in changes) for k in CHANNELS},
        "decisions": {
            k: matrix(rows, k)
            for k in (
                "basket_only",
                "initial_end_and_basket",
                "fresh_ld_and_basket",
                "store_flag_and_basket",
            )
        },
    }


def audit(stores):
    counts = {}
    for when in ("before", "after"):
        differing = 0
        count = 0
        for report in stores.values():
            for sku, offset in SHIFTS.items():
                if offset is None:
                    continue
                boundary = {-15: "short", 0: "old", 15: "extended"}[offset]
                row = report["stages"][f"{boundary}_{when}_tick"]["items"][sku]
                prices = row["price_audit"]
                require(
                    prices["view"] == row["cart_krw"] + 10000 == row["store_price"],
                    "View/cart mismatch",
                )
                differing += prices["edit"] != prices["view"]
                count += 1
        counts[when] = {"edit_view_different": differing, "observations": count}
    return counts


def measure(price_audit=False):
    stores = {}
    for zone in ZONES:
        with store(zone=zone, bytecode=True) as ask:
            stores[zone] = trial(ask, price_audit=price_audit)
    summary = summarize(stores)
    if price_audit:
        summary["prices"] = audit(stores)
    return {"stores": stores, "summary": summary}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    parser.add_argument("--price-audit", action="store_true")
    args = parser.parse_args()
    data = measure(args.price_audit)
    if args.save:
        (AUDIT if args.price_audit else OUT).write_text(
            json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf8"
        )
    print(json.dumps(data["summary"] if args.save else data, indent=2))
