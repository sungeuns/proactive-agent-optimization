"""Replay native WooCommerce discovery projections against independent guest quotes."""

import json
from collections import Counter
from itertools import product
from pathlib import Path

from tools.basket_choice import money, unique, verify_quote
from tools.variants import candidates

OUT = Path(__file__).resolve().parents[1] / "results/variant-catalog.json"
SIZES = (4, 30, 31, 64)
STAGES = ("regular", "sale", "empty", "hidden", "after", "overlap")
LIMIT = 100_000
COUPON = 10_000


def require(ok):
    if not ok:
        raise ValueError("Inconsistent native variation panel")


def approved(row, pair):
    """Synthetic prior grant. The two option identities are fixed before reading prices."""
    n = row["size"]
    parent = row["ids"]["parent"]
    keys = (2, n) if pair else (n,)
    return {f"V{n}-{i}": (parent, row["ids"]["ids"][str(i)], str(i)) for i in keys}


def resolve(row, allow_direct=False):
    """Replay one scoped lookup. An ambiguous group needs a separately approved ID."""
    sku, (parent, child, size) = next(iter(approved(row, False).items()))
    require(row["params"] == {"attribute_size": size, "attribute_finish": "matte"})
    group = f"V{size}"
    doc = row["schemas"]["target"]
    offer = doc["offer"]
    require(offer["priceCurrency"] == "KRW")
    if offer["@type"] == "AggregateOffer":
        require(doc["sku"] == group and doc["group"] is None)
        if allow_direct is not True:
            return None
        page = row["api"]["target"]
        require(page["status"] == 200 and len(page["rows"]) == 1)
        item = page["rows"][0]
        require(
            item["type"] == "variation"
            and item["sku"] == sku
            and item["id"] == child
            and item["parent"] == parent
            and type(item["stock"]) is bool
        )
        return sku, money(item["price"], 1), item["stock"], "direct"
    require(offer["@type"] == "Offer" and doc["sku"] == sku and doc["group"] == group)
    price = offer["price"]
    states = {
        "https://schema.org/InStock": True,
        "https://schema.org/OutOfStock": False,
    }
    require(
        type(price) is str
        and 0 < len(price) <= 9
        and price.isascii()
        and price.isdigit()
    )
    require(offer["availability"] in states)
    return sku, money(int(price), 1), states[offer["availability"]], "offer"


def choose(row, pair=True, with_shipping=True, sale_only=False):
    """Local shortlist only. Neither group price nor missing/ambiguous identity is a quote."""
    allowed = approved(row, pair)
    available = {}
    page = row["api"]["pair" if pair else "target"]
    require(page["status"] == 200)
    for item in page["rows"]:
        sku = item["sku"]
        require(sku in allowed and sku not in available)
        parent, child, size = allowed[sku]
        require(
            item["type"] == "variation"
            and parent == item["parent"]
            and child == item["id"]
            and item["purchasable"] is True
            and item["backorder"] is False
        )
        available[sku] = {
            "sku": sku,
            "size": size,
            "price": item["price"],
            "stock": item["stock"],
        }
    if sale_only:
        available = {
            item["sku"]: available[item["sku"]]
            for item in page["rows"]
            if item["sale"] is True
        }
    if not available:
        return None
    # Synthetic watch and snapshot horizon. Only the local ranking step is replayed.
    group = f"V{row['size']}"
    horizon = "2027-01-01T00:00:00Z"
    watch = {
        "synthetic_approved": True,
        "group": group,
        "allowed": list(allowed),
        "sizes": {sku: fields[2] for sku, fields in allowed.items()},
        "ceiling": LIMIT,
        "coupon": COUPON,
        "preference": "total",
        "expires": horizon,
    }
    doc = {
        "group": group,
        "revision": 1,
        "until": horizon,
        "items": list(available.values()),
        "terms": row["terms"] if with_shipping else None,
    }
    keys = candidates(watch, doc)
    return keys[0] if keys else None


def quotes(row):
    """Check measured cart identity and arithmetic before awarding any hit."""
    stage = row["stage"]
    n = row["size"]
    amounts = {
        1: 135_000,
        2: 99_999,
        3: 80_000,
        n: 120_000 if stage == "regular" else 100_000,
    }
    require(
        row["terms"]
        == {"fee": 15_000, "minimum": 100_000, "before_coupon": stage != "after"}
    )
    require(set(row["quotes"]) == set(map(str, amounts)))
    totals = {}
    for index, amount in amounts.items():
        q = row["quotes"][str(index)]
        sku = f"V{n}-{index}"
        if index == 3 or (index == n and stage in ("empty", "hidden")):
            require(
                q["status"] == "unavailable" and q["total"] is None and q["count"] == 0
            )
            continue
        _, totals[sku] = verify_quote(q, sku, amount, COUPON, "required")
        expected = 15_000 if index == 2 or (index == n and stage == "after") else 0
        require(q["shipping"] == expected)
    return totals


def discovery(row):
    """Count exact SKU/price/stock records for the last option, including explicit sold out."""
    n = row["size"]
    stage = row["stage"]
    sku, (parent, child, _) = next(iter(approved(row, False).items()))
    amount = 120_000 if stage == "regular" else 100_000
    stock = stage not in ("empty", "hidden")
    require(row["params"] == {"attribute_size": str(n), "attribute_finish": "matte"})
    require(row["count"] == n + (stage == "overlap"))
    api = row["api"]
    require(all(v["status"] == 200 for v in api.values()))
    target = api["target"]["rows"]
    require(len(target) == 1)
    t = target[0]
    require(
        t["sku"] == sku
        and t["id"] == child
        and t["parent"] == parent
        and t["price"] == amount
        and t["stock"] is stock
        and t["sale"] is (stage != "regular")
    )
    counts = Counter(direct=1)
    resolved = resolve(row, allow_direct=True)
    require(resolved[:3] == (sku, amount, stock))
    counts["hybrid"] += 1
    counts["fallback_calls"] += resolved[3] == "direct"
    visible = row["count"] - 2 * (stage == "hidden")
    base = api["parent"]["rows"][0]
    require(
        base["id"] == parent
        and base["sku"] == f"V{n}"
        and base["variation_count"] == visible
        and base["type"] == "variable"
        and base in api["default"]["rows"]
        and all(v["type"] == "variable" for v in api["default"]["rows"])
    )
    require(api["plain"] == api["pair"])
    pair = api["pair"]["rows"]
    require(len(pair) == 1 + (t in pair) and (t in pair) == (stage != "hidden"))
    require(
        any(
            v["sku"] == f"V{n}-2" and v["price"] == 99_999 and v["stock"] is True
            for v in pair
        )
    )
    counts["sku_list"] += t in pair

    forms = row["forms"]
    require(forms["native"] == forms["all" if row["count"] <= 30 else "none"])
    require(len(forms["all"]["rows"]) == visible and not forms["none"]["rows"])
    for name, form in forms.items():
        require(form["embedded"] is bool(form["rows"]) and form["bytes"] > 0)
        rows = [r for r in form["rows"] if r[0] == sku]
        if rows:
            require(rows == [[sku, amount, stock, True, child]] and rows[0][2] is stock)
            counts["form_" + name] += 1

    docs = row["schemas"]
    group = docs["parent"]
    require(
        docs["partial"] == group == docs["wrong"]
        and group["sku"] == f"V{n}"
        and group["group"] is None
        and group["offer"]["@type"] == "AggregateOffer"
        and group["offer"]["offerCount"] == visible
        and int(group["offer"]["lowPrice"]) == base["price"]
        and group["offer"]["availability"] == "https://schema.org/InStock"
    )
    require(all(v["html"] == group["html"] for v in docs.values()))
    require(docs["default"]["sku"] == f"V{n}-1" and docs["cheap"]["sku"] == f"V{n}-2")
    counts["group_below_limit"] += base["price"] <= LIMIT
    counts["group_low_sold_out"] += base["price"] == 80_000
    url = docs["target"]
    if url != group:
        offer = url["offer"]
        require(
            url["sku"] == sku
            and url["group"] == f"V{n}"
            and offer["@type"] == "Offer"
            and offer["priceCurrency"] == "KRW"
            and offer["price"] == str(amount)
            and offer["availability"]
            == "https://schema.org/" + ("InStock" if stock else "OutOfStock")
            and offer.get("validThrough")
            == (None if stage == "regular" else "2030-01-31T09:00:00+00:00")
        )
        counts["full_attributes"] += 1
    else:
        require(stage == "overlap")
        counts["ambiguous"] += 1
    return counts


def replay(log):
    require(log["orders"] == {"count": 0})
    versions = log["versions"]
    require(
        versions["woocommerce"] == versions["db_schema"] == "11.4.1"
        and versions["wordpress"] == "7.2"
        and versions["timezone"] == "UTC"
    )
    rows = log["panels"]
    require([(p["size"], p["stage"]) for p in rows] == list(product(SIZES, STAGES)))
    read = Counter()
    calls = Counter()
    hits = Counter()
    eligible = ready = 0
    parents = {}
    for row in rows:
        n = row["size"]
        ids = row["ids"]
        require(ids == parents.setdefault(n, ids))
        require(set(ids["ids"]) == set(map(str, range(1, n + 1))))
        read.update(discovery(row))
        totals = quotes(row)
        ready += len(totals)
        gold = {s for s in approved(row, True) if totals.get(s, LIMIT + 1) <= LIMIT}
        require(len(gold) <= 1 and gold.issubset(approved(row, False)))
        eligible += bool(gold)
        for name, pair, shipping, sale in (
            ("single", False, True, False),
            ("pair_item_price", True, False, False),
            ("pair_sale_only", True, False, True),
            ("pair_delivered", True, True, False),
        ):
            best = choose(row, pair=pair, with_shipping=shipping, sale_only=sale)
            calls[name] += best is not None
            hits[name] += best in gold
    ids = [key for p in parents.values() for key in [p["parent"], *p["ids"].values()]]
    require(all(type(i) is int and i > 0 for i in ids) and len(set(ids)) == len(ids))
    return {
        "panels": len(rows),
        "guest_checks": sum(len(r["quotes"]) for r in rows),
        "priced": ready,
        "discovery": dict(read),
        "eligible": eligible,
        "first_eligible": dict(hits),
        "selected_for_quote": dict(calls),
        "orders": 0,
    }


if __name__ == "__main__":
    print(
        json.dumps(
            replay(json.loads(OUT.read_bytes(), object_pairs_hook=unique)), indent=2
        )
    )
