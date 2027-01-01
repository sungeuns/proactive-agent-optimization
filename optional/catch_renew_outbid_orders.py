"""Historical stress on pairs of completed orders. No simultaneous quotes observed."""

import argparse
import json
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
from zipfile import ZipFile

from . import zone_history as source

OUT = source.ROOT / "results/measured/catch-renew-outbid-orders.json"
PIN = "12367bd1459ab2689d6fbd1bac0796aa0c358dd5f074212cd90c75302f0a8e0f"
CREDIT = source.CREDIT | {
    "changes": "Compared simulated single checks on pairs of distinct-seller delivered orders for the same product. Aggregates only."
}
AREAS = ("state", "prefix", "buyer")
DAYS = (0, 7, 30)
ARMS = ("item", "coldA", "coldB", "last", "warmA", "warmB", "both")
BASE = dict(
    zip(ARMS, ("item", "item", "item", "last", "last", "last", "last"), strict=True)
)
FIELDS = (
    "checksA",
    "hitsA",
    "hitsB",
    "notBest",
    "extraCentsOnHits",
    "new",
    "lost",
    "swap",
)
TOTALS = (
    "trials",
    "targets",
    "priorTie",
    "currentTie",
    "changedA",
    "changedB",
    "sameItems",
    "onlyFee",
)
COVER = (
    "pairs",
    "sameItemPrice",
    "differentFreight",
    "strictFlip",
    "neither",
    "one",
    "conflict",
    "both",
)
SETS = (
    "sameDay",
    "week",
    "month",
    "distinct",
    "tieRuleB",
    "once",
    "oncePerProduct",
    "excludingLargest",
)


def need(ok):
    if not ok:
        raise ValueError("Inconsistent Olist pair evidence")


def previous(group, seller, day):
    paid = [r for r in group if r.delivered < day and r.seller == seller]
    if not paid:
        return None
    since = max(r.day for r in paid)
    versions = {(r.price, r.cost) for r in paid if r.day == since}
    return versions.pop() if len(versions) == 1 else "conflict"


def pairs(orders, area):
    """No cross-day leakage. Keys for multiple scopes are always nested."""
    groups = defaultdict(list)
    for i, r in enumerate(orders):
        key = (r.product, r.state, r.prefix, r.buyer)[: 2 + AREAS.index(area)]
        groups[key].append((i, r))
    for group in groups.values():
        if len({r.seller for _, r in group}) < 2:
            continue
        rows = [r for _, r in group]
        for (i, x), (j, y) in combinations(group, 2):
            if x.seller == y.seller or y.day - x.day > max(DAYS):
                continue
            earlier = [previous(rows, r.seller, x.day) for r in (x, y)]
            yield i, j, x, y, earlier


def blank():
    return dict.fromkeys(TOTALS, 0) | {k: dict.fromkeys(FIELDS, 0) for k in ARMS}


def score(stats, x, y, earlier, prefer=0):
    # A is cheaper at registration. Old prices and costs may come from different days.
    (a, u), (b, v) = sorted(
        zip(earlier, (x, y), strict=True),
        key=lambda item: (sum(item[0]), item[1].seller),
    )
    limit = sum(a)
    totals = [u.price + u.cost, v.price + v.cost]
    best = min(totals)
    stats["trials"] += 1
    stats["targets"] += best < limit
    stats["priorTie"] += limit == sum(b)
    stats["currentTie"] += totals[0] == totals[1]
    stats["changedA"] += a[1] != u.cost
    stats["changedB"] += b[1] != v.cost
    same = (u.price, v.price) == (a[0], b[0])
    stats["sameItems"] += same
    stats["onlyFee"] += same and best < limit
    predictions = (
        (0, 0),
        (u.cost, 0),
        (0, v.cost),
        (a[1], b[1]),
        (u.cost, b[1]),
        (a[1], v.cost),
        (u.cost, v.cost),
    )
    decisions = {}
    for name, (fa, fb) in zip(ARMS, predictions, strict=True):
        values = [u.price + fa, v.price + fb]
        selected = prefer if values[0] == values[1] else int(values[0] > values[1])
        total = totals[selected]
        hit = total < limit
        decisions[name] = selected if hit else None
        baseline = decisions[BASE[name]]
        row = stats[name]
        row["checksA"] += selected == 0
        row["hitsA"] += hit and selected == 0
        row["hitsB"] += hit and selected == 1
        row["notBest"] += total > best
        row["extraCentsOnHits"] += (total - best) if hit else 0
        row["new"] += hit and baseline is None
        row["lost"] += not hit and baseline is not None
        row["swap"] += hit and baseline is not None and baseline != selected


def compare(orders):
    orders = sorted(
        orders,
        key=lambda r: (
            r.day,
            r.seller,
            r.buyer,
            r.prefix,
            r.price,
            r.cost,
            r.delivered,
        ),
    )
    coverage, trials = {}, []
    for area in AREAS:
        series = coverage[area] = {str(d): dict.fromkeys(COVER, 0) for d in DAYS}
        for i, j, x, y, old in pairs(orders, area):
            status = (
                "conflict"
                if "conflict" in old
                else ("both", "one", "neither")[old.count(None)]
            )
            for d in DAYS:
                if y.day - x.day > d:
                    continue
                stats = series[str(d)]
                stats["pairs"] += 1
                stats["sameItemPrice"] += x.price == y.price
                stats["differentFreight"] += x.cost != y.cost
                stats["strictFlip"] += (x.price - y.price) * (
                    x.price + x.cost - y.price - y.cost
                ) < 0
                stats[status] += 1
            if area == "state" and status == "both":
                trials.append((j, i, x, y, old))
    result = {k: blank() for k in SETS}
    used = set()
    by_product = Counter()
    target_products = Counter()
    for j, i, x, y, old in sorted(trials):
        score(result["month"], x, y, old)
        if x.day == y.day:
            score(result["sameDay"], x, y, old)
        if y.day - x.day > 7:
            continue
        score(result["week"], x, y, old)
        score(result["tieRuleB"], x, y, old, prefer=1)
        if sum(old[0]) != sum(old[1]):
            score(result["distinct"], x, y, old)
        if i not in used and j not in used:
            score(result["once"], x, y, old)
            used.update((i, j))
        if not by_product[x.product]:
            score(result["oncePerProduct"], x, y, old)
        by_product[x.product] += 1
        if min(x.price + x.cost, y.price + y.cost) < min(map(sum, old)):
            target_products[x.product] += 1
    if by_product:
        largest = min(by_product, key=lambda sku: (-by_product[sku], sku))
        for _, _, x, y, old in trials:
            if y.day - x.day <= 7 and x.product != largest:
                score(result["excludingLargest"], x, y, old)
    concentration = {
        "products": len(by_product),
        "largest": max(by_product.values(), default=0),
        "withTarget": len(target_products),
        "largestTarget": max(target_products.values(), default=0),
    }
    return {"coverage": coverage, "comparisons": result, "weekProducts": concentration}


def hits(r):
    return r["hitsA"] + r["hitsB"]


def audit_row(r):
    need(set(r) == set(TOTALS + ARMS))
    n, t = r["trials"], r["targets"]
    need(all(type(r[k]) is int and 0 <= r[k] <= n for k in TOTALS))
    need(r["onlyFee"] <= min(t, r["sameItems"]))
    for name in ARMS:
        arm = r[name]
        need(
            set(arm) == set(FIELDS)
            and all(type(x) is int and x >= 0 for x in arm.values())
        )
        need(arm["hitsA"] <= arm["checksA"] <= n - arm["hitsB"])
        need(0 <= t - hits(arm) <= arm["notBest"] <= n - r["currentTie"])
        baseline = hits(r[BASE[name]])
        need(hits(arm) == baseline + arm["new"] - arm["lost"])
        need(arm["new"] <= t - baseline and arm["lost"] + arm["swap"] <= baseline)
        if not arm["notBest"]:
            need(not arm["extraCentsOnHits"])
        if name == BASE[name]:
            need(not any(arm[k] for k in ("new", "lost", "swap")))
    need(r["both"]["notBest"] == 0 and not r["both"]["lost"])
    need(r["coldA"]["checksA"] <= r["item"]["checksA"] <= r["coldB"]["checksA"])


def audit(doc):
    need(doc["credit"] == CREDIT and doc["source"] == source.ZIP_SHA)
    need(source.digest(source.OUT) == source.PIN)
    need(doc["counts"] == json.loads(source.OUT.read_bytes())["counts"])
    layers = doc["coverage"]
    need(set(layers) == set(AREAS))
    for i, area in enumerate(AREAS):
        need(set(layers[area]) == set(map(str, DAYS)))
        for j, d in enumerate(DAYS):
            c = layers[area][str(d)]
            n = c["pairs"]
            need(
                set(c) == set(COVER)
                and all(type(x) is int and 0 <= x <= n for x in c.values())
            )
            need(
                sum(c[k] for k in COVER[4:]) == n
                and c["strictFlip"]
                <= min(n - c["sameItemPrice"], c["differentFreight"])
            )
            for key in COVER[:4]:
                if i:
                    need(c[key] <= layers[AREAS[i - 1]][str(d)][key])
                if j:
                    need(c[key] >= layers[area][str(DAYS[j - 1])][key])
    results = doc["comparisons"]
    need(set(results) == set(SETS))
    for r in results.values():
        audit_row(r)
    for k, d in zip(SETS[:3], DAYS, strict=True):
        need(results[k]["trials"] == layers["state"][str(d)]["both"])
    w = results["week"]
    need(all(w[k] == results["tieRuleB"][k] for k in TOTALS))
    need(results["distinct"]["trials"] == w["trials"] - w["priorTie"])
    need(not results["distinct"]["priorTie"])
    for k in ("once", "distinct", "oncePerProduct", "excludingLargest"):
        need(all(results[k][field] <= w[field] for field in TOTALS))
    p = doc["weekProducts"]
    need(w["trials"] - results["excludingLargest"]["trials"] == p["largest"])
    need(
        p["products"]
        == results["oncePerProduct"]["trials"]
        <= results["once"]["trials"]
    )
    need(
        0 <= p["withTarget"] <= p["products"]
        and 0 <= p["largestTarget"] <= min(p["largest"], w["targets"])
    )
    need(p["largest"] <= w["trials"] <= p["products"] * p["largest"])


def replay(cache=source.SOURCE):
    need(source.digest(cache) == source.ZIP_SHA)
    with ZipFile(cache) as archive:
        need(len(set(archive.namelist())) == len(archive.namelist()))
        orders, counts = source.purchase_rows(
            *(source.read(archive, k) for k in source.HEADERS)
        )
    doc = {"credit": CREDIT, "source": source.ZIP_SHA, "counts": counts} | compare(
        orders
    )
    audit(doc)
    return doc


def verified():
    need(source.digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes())
    audit(data)
    return data


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", type=Path, default=source.SOURCE)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    data = verified()
    if args.replay:
        need(replay(args.cache) == data)
    w = data["comparisons"]["week"]
    print(
        "Olist matched stress", w["trials"], w["targets"], {k: hits(w[k]) for k in ARMS}
    )


if __name__ == "__main__":
    main()
