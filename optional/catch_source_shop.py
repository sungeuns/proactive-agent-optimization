"""Offline audit of real, local WooCommerce observations and device permissions."""

import json
import re
from collections import Counter
from datetime import datetime, timezone
from statistics import median

from tools.sale_times import unique

from . import catch_finish_shop as prior
from . import catch_source_shop_run as run
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

SKU, PEER, CAP = prior.SKU, prior.PEER, prior.CAP
FILE = run.FILE
PIN = "05a7b7d494bb054cbe72d872d27e7484f19a8f2be5353d8ec8ce523f92b10c04"
INPUTS = "e5010c436bead5caba2fc0d202ab54b921b0f98804f0401e48c203ca450c7885"
clock, reply = prior.clock, prior.reply
FIELDS = "id,mpn,price,sale_price,sale_price_effective_date,shipping,availability,observed_at"


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return doc


def stamp(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def seller(record, t, spec, last):
    begin, info, end = record
    clock(t, begin, info["at"], end)
    unit, fee = spec
    saved = unit != "keep"
    if not saved:
        unit, start, until = last["unit"], last["start"], last["until"]
    elif unit == "regular":
        unit, start, until = 120000, 0, 0
    else:
        start = info["start"]
        need(start % 1000 == 0 and begin - 999 <= start <= info["at"])
        until = start + 90000
    if until:
        clock(start, info["at"], end, until - 1)
    exact(
        info,
        {
            "at": info["at"],
            "unit": unit,
            "fee": 0 if fee == "free" else fee,
            "start": start,
            "until": until,
            "product_save": saved,
        },
    )
    return info, end


def product(row, sku, number, unit):
    html = row["html"]
    # Only use native WooCommerce price markup. On sale the <del> value is obsolete.
    amounts = re.findall(r"<bdi>([0-9,]+)<span ", html)
    if "<ins " in html:
        need("<del " in html and len(amounts) == 2 and amounts[0] == "120,000")
        amounts = re.findall(r"<ins [^>]+><span [^>]+><bdi>([0-9,]+)<span ", html)
    (amount,) = amounts
    exact(amount, f"{unit:,}")
    exact(html.count("&#8361;") >= 1, True)
    exact(
        row,
        {
            "id": number,
            "sku": sku,
            "currency": "KRW",
            "minor": 0,
            "stock": True,
            "price": str(unit),
            "regular": "120000",
            "html": html,
        },
    )
    return int(amount.replace(",", ""))


def observations(step, t, ids, edit, stats):
    """Check independent guest cart totals, native listings and every CSV byte."""
    a, csv, b = step["csv"]
    clock(t, a, b)
    at = int(datetime.fromisoformat(csv.splitlines()[1].rsplit(",", 1)[1]).timestamp())
    clock(a // 1000, at, b // 1000)
    start, batch, end = step["products"]
    clock(t, start, batch["at"], end)
    exact(sorted(batch), ["at", "products"])
    exact(sorted(batch["products"]), sorted(ids))
    exact(sorted(step["carts"]), sorted(ids))
    times = [b, end]
    rows = [FIELDS]
    totals = {}
    listing = {}
    for sku in (SKU, PEER):
        unit = edit["unit"] if sku == SKU else 120000
        until = edit["until"] if sku == SKU else 0
        fee = edit["fee"]
        item = batch["products"][sku]
        html = product(item, sku, ids[sku], unit)
        record = step["carts"][sku]
        # This validator enforces one item, currency, availability, SKU, exact
        # components, dates, start and completion of each guest quote.
        prior.cart(
            record,
            sku,
            {"items": {sku: (unit, fee, True)}, "until": until},
            t,
            until or 10**13,
        )
        times.append(record[2])
        totals[sku] = record[1]["total"]
        sale = f"{unit} KRW" if until else ""
        period = (
            f"{stamp(edit['start'] // 1000)}/{stamp(until // 1000)}" if until else ""
        )
        rows.append(
            f"{sku},WC-{ids[sku]},120000 KRW,{sale},{period},KR:::{fee} KRW,in_stock,{stamp(at)}"
        )
        if sku == SKU:
            listing = {
                "html": html,
                "products": int(item["price"]),
                "fee": record[1]["fee"],
                "cart": totals[sku],
            }
        stats["product_gets"] += 1
        stats["reference_carts"] += 1
        stats["html_bytes"] += len(item["html"].encode())
    exact(csv, "\n".join(rows) + "\n")
    time, parsed, _ = run.source.parse(csv.encode("ascii"))
    exact([time, parsed], [at, totals])
    stats["matched"] += len(totals)
    stats["exports"] += 1
    stats["csv_bytes"] += len(csv)
    listing["csv"] = parsed[SKU]
    return max(times), (at, totals), listing


def publication(step, t, tables, stats):
    _, lines = prior.ring.publication("fresh", tables)
    journal = "\n".join(lines) + "\n"
    exact(step["journal"], journal)
    a, result, b = step["publish"]
    clock(t, a, b)
    exact(
        result,
        {
            "status": "posted",
            "end": tables[-1][0],
            "bytes": len(journal),
            "units": 2,
            "sha256": digest(journal.encode("ascii")),
        },
    )
    stats["posted"] += 1
    stats["new_bytes"] += len(lines[-1]) + 1
    stats["published_bytes"] += len(journal)
    return b


def receipt(record, t, expected):
    a, reply, b = record
    clock(t, a, b)
    exact(reply, expected)
    return b


def opportunity(values):
    return values[-1] <= CAP and any(price > CAP for price in values[:-1])


def device(step, t, tables, edit, name, watch, stats, keys):
    keys.update(("clocks", "consume"))
    at = tables[-1][0]
    a, result, b = step["consume"]
    clocks = step["clocks"]
    clock(t, a, *clocks, b)
    stats["reads"] += 1
    stats["read_bytes"] += len(step["journal"])
    prices = [board[SKU] for _, board in tables]
    if not opportunity(prices):
        exact(len(clocks), 1)
        exact(result, reply("waiting"))
        return b, "waiting"
    saved = edit["at"]
    if name == "late":
        clock(saved + 1600, a)
    exact(len(clocks), 2)
    high = max(second for second, board in tables if board[SKU] > CAP)
    expiry = min(watch["stop"], high + 10800) * 1000
    if clocks[-1] >= min(at * 1000 + 5000, expiry) - 3630:
        exact(result, reply("too_late"))
        return b, "too_late"
    exact(result, reply("fetch", end=at, claimed_ms=clocks[-1]))
    keys.update(("consent", "verify"))
    stats["fetch"] += 1
    stats["verify_bytes"] += len(step["journal"])
    exact(step["consent"], name != "withdrawn")
    if not step["consent"]:
        return receipt(step["verify"], b, reply("withdrawn")), "withdrawn"
    limit = min(expiry, saved + 5000, edit["until"])
    if step["verify"][0] >= limit - 3630:
        return receipt(step["verify"], b, reply("late")), "late"
    t = receipt(
        step["verify"],
        b,
        reply(
            "checkout",
            sku=SKU,
            series="Coast",
            saved=saved,
            sale=edit["until"],
            start_before_ms=limit - 3630,
        ),
    )
    keys.update(("fresh", "finish", "repeat"))
    if name == "shipping":
        keys.add("challenge")
        edit, t = seller(step["challenge"], t, ("keep", 6000), edit)
    cart = step["fresh"]
    prior.cart(
        cart,
        SKU,
        {"items": {SKU: (edit["unit"], edit["fee"], True)}, "until": edit["until"]},
        t,
        edit["until"],
    )
    stats["fresh_carts"] += 1
    now = step["finish"][0]
    if now >= limit - 3630:
        expected = reply("late")
    elif cart[1]["total"] != prices[-1]:
        expected = reply("cart")
    elif now >= cart[1]["at"] + 1600:
        expected = reply("stale")
    else:
        expected = reply(
            "local_card",
            currency="KRW",
            duration_ms=3500,
            issued_ms=now,
            remove_by_ms=limit,
            sku=SKU,
            start_before_ms=min(limit - 3630, cart[1]["at"] + 1600),
            total=prices[-1],
        )
    t = receipt(step["finish"], cart[2], expected)
    status = expected["status"]
    t = receipt(step["repeat"], t, reply("spent" if status == "local_card" else status))
    return t, status


def score(views, methods):
    data = {key: [v[key] for v in views] for key in views[0]}
    prices = data["cart"]
    eligible = opportunity(prices)
    data["html_first_fee"] = [v["html"] + data["fee"][0] for v in views]
    data["html_actual_fee"] = [v["html"] + v["fee"] for v in views]
    for key in ("html", "products", "csv", "html_first_fee", "html_actual_fee"):
        for use in ("latest", "history"):
            series = data[key] if use == "history" else data[key][::2]
            correct = opportunity(series)
            stat = methods.setdefault(f"{key}_{use}", Counter(tp=0, fp=0, fn=0, tn=0))
            stat[("t" if correct == eligible else "f") + ("p" if correct else "n")] += 1
    return prices, eligible


def grade(doc):
    exact(sorted(doc), ["after", "before", "cases", "grant", "seed", "sources"])
    exact(doc["sources"], run.sources())
    exact(digest(canonical(doc["sources"])), INPUTS)
    exact(doc["before"], doc["after"])
    exact(doc["before"], {"orders": 0, "sessions": 1})
    grant = doc["grant"]
    ids = {sku: int(k) for k, sku in grant["items"].items()}
    exact(sorted(ids), [SKU, PEER])
    exact(
        grant,
        {
            "profile": "KR-single-no-extras-v1",
            "items": {str(k): v for v, k in ids.items()},
            "until": grant["until"],
        },
    )
    _, t = prior.prior.audit.edit(doc["seed"], 0, (120000, 99000), 12000)
    exact(sorted(doc["cases"]), sorted(run.CASES))
    stats = Counter()
    cases = {}
    methods = {}
    for name, ops in run.CASES.items():
        row = doc["cases"][name]
        exact(sorted(row), ["arm", "steps", "watch"])
        watch = row["watch"]
        exact(
            watch,
            {
                "series": "Coast",
                "sku": SKU,
                "cap": 100000,
                "stop": row["arm"][0] // 1000 + 120,
            },
        )
        t = receipt(row["arm"], t, reply("armed"))
        tabs, views = [], []
        edit = None
        for i, (step, spec) in enumerate(zip(row["steps"], ops, strict=True)):
            keys = {"edit", "csv", "products", "carts"}
            edit, t = seller(step["edit"], t, spec, edit)
            t, table, view = observations(step, t, ids, edit, stats)
            tabs.append(table)
            views.append(view)
            if i == 0:
                clock(row["arm"][2], table[0] * 1000)
            if name == "clock_gap" and i == 2:
                clock((edit["at"] // 1000 + 1) * 1000, step["csv"][0])
                keys.add("hold")
                exact(step["hold"], "clock")
                status = "clock"
            else:
                exact(edit["at"] // 1000, table[0])
                keys.update(("publish", "journal"))
                t = publication(step, t, tabs, stats)
                if i != 1:
                    t, status = device(step, t, tabs, edit, name, watch, stats, keys)
            exact(sorted(step), sorted(keys))
        prices, op = score(views, methods)
        eligible = op and name not in ("shipping", "withdrawn")
        card = status == "local_card"
        stats["opportunities"] += op
        stats["eligible"] += eligible
        stats["cards"] += card
        stats["false_cards"] += card and not eligible
        stats["short"] += opportunity(prices[:2]) and not op
        cases[name] = {
            "prices": prices,
            "opportunity": op,
            "eligible": eligible,
            "status": status,
            "latency_ms": step["finish"][0] - edit["at"] if card else None,
        }
        clock(t, grant["until"] * 1000 - 1)
    stats["cart_requests"] = 3 * (stats["reference_carts"] + stats["fresh_carts"])
    stats["median_ms"] = median(
        r["latency_ms"] for r in cases.values() if r["status"] == "local_card"
    )
    return {
        "cases": cases,
        "methods": methods,
        "orders": doc["after"]["orders"],
        **stats,
    }


if __name__ == "__main__":
    result = grade(read())
    print(json.dumps({k: v for k, v in result.items() if k != "cases"}, indent=2))
