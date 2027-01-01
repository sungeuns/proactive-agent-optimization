"""Regrade the synthetic WooCommerce group collections from saved REST responses."""

import json
from collections import Counter
from pathlib import Path

from tools.basket_choice import verify_quote

SIZES = (4, 31, 100, 101, 240)
OUT = Path(__file__).resolve().parents[1] / "results/fresh-group.json"


def check(test):
    if not test:
        raise ValueError("Inconsistent synthetic group evidence")


def exact(left, right):
    check(json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True))


def status(obj, http=200):
    check(obj["status"] == http)
    for field in ("bytes", "queries", "startup"):
        check(type(obj[field]) is int and obj[field] > 0)
    check(obj["error"] == ("rest_invalid_param" if http == 400 else None))


def batch(pages, expected, chunk=100, subset=None, *, start=1):
    count = len(expected)
    total_pages = (count + chunk - 1) // chunk
    numbers = list(range(start, total_pages + 1)) if subset is None else subset
    check(len(pages) == len(numbers))
    out = []
    for obj, no in zip(pages, numbers, strict=True):
        status(obj)
        check(
            obj["total"] == count
            and obj["pages"] == total_pages
            and not obj["children"]
        )
        exact(obj["rows"], expected[(no - 1) * chunk : no * chunk])
        out.extend(obj["rows"])
    return out


def get_one(item, expected, children=None):
    status(item)
    check(item["pages"] is None and item["total"] is None)
    exact(item["rows"], [expected])
    exact(item["children"], children or [])


def model(parent, ids, stage):
    n = len(ids)
    rows = []
    for i, child in enumerate(ids, 1):
        price = {1: 135000, 2: 99999, 3: 80000, n: 150000}.get(i, 130000 + i)
        sale = stage != "before" and i == n
        if sale:
            price = 100000
        if i == 1 and (stage == "changed" or (stage == "hidden" and n > 100)):
            price = 100001
        stock = i != 3 and (i != n or stage != "hidden")
        rows.append([child, parent, f"V{n}-{i}", price, stock, True, False, sale])
    return rows


def costs(pages):
    return [
        len(pages),
        *(sum(p[key] for p in pages) for key in ("bytes", "queries", "startup")),
    ]


def mixed(rows, current):
    seen = Counter(row[0] for row in rows)
    inventory = {row[0]: row for row in current}
    return {
        "missing": [r[2] for r in current if r[0] not in seen],
        "duplicate": [inventory[k][2] for k, count in seen.items() if count > 1],
        "stale": [r[2] for r in rows if inventory[r[0]] != r],
    }


def audit(record):
    parent = record["parent"]
    ids = record["ids"]
    n = record["size"]
    check(
        n == len(ids) and n in SIZES and ids == sorted(set(ids)) and parent not in ids
    )
    check(all(type(x) is int and x > 0 for x in [parent, *ids]))
    before = record["before"]
    after = record["after"]
    hidden = record["hidden"]
    initial = model(parent, ids, "before")
    current = model(parent, ids, "sale")
    sold = model(parent, ids, "hidden")
    batch(before["group"], initial)
    by_price = lambda r: r[3]
    head = batch([before["price"]], sorted(initial, key=by_price), subset=[1])
    rows = batch(after["group"], current)
    batch(after["full"], current)
    batch([after["default"]], current[::-1], 10, [1])
    batch(after["bound"], [r for r in current if r[3] <= 110000])
    pair = [current[1], current[-1]]
    for key in ("pair", "subset"):
        batch([after[key]], pair)
    status(after["large"], 400)
    check(not after["large"]["rows"])
    get_one(after["summary"], [parent, 0, f"V{n}", 80000, True, True, False, True], ids)
    check(len(after["direct"]) == n)
    for sample, option in zip(after["direct"], current, strict=True):
        get_one(sample, option)
    batch(hidden["group"], [r for r in sold if r[4]])
    batch([hidden["pair"]], [sold[1]])
    get_one(hidden["direct"], sold[-1])
    check(len(after["control"]) == 2)
    for receipt, option, amount in (
        (before["quote"], initial[-1], 140000),
        (after["control"][0], pair[0], 104999),
        (after["control"][1], pair[1], 90000),
    ):
        check(
            verify_quote(receipt, option[2], option[3], 10000, "required")
            == ("use", amount)
        )
    exact(
        hidden["quote"],
        dict.fromkeys(
            ("sku", "currency", "decimals", "shipping", "discount", "tax", "total")
        )
        | {"status": "unavailable", "count": 0, "coupon_applied": False},
    )
    figures = {
        "all_ids": costs(after["direct"]),
        "all_rows": costs(after["group"]),
        "full": costs(after["full"]),
        "pair_ids": costs([after["direct"][1], after["direct"][-1]]),
        "pair": costs([after["pair"]]),
        "bound": costs(after["bound"]),
        "summary": costs([after["summary"]]),
        "default": costs([after["default"]]),
        "hidden_recover": costs([hidden["pair"], hidden["direct"]]),
    }
    outcome = {
        "n": n,
        "costs": figures,
        "summary_mismatch": sum(
            row[3:5] != after["summary"]["rows"][0][3:5] for row in rows
        ),
    }
    if n > 100:
        two = record["changed"]
        tail = batch(after["price"], sorted(current, key=by_price), start=2)
        new = model(parent, ids, "changed")
        last = batch(two["tail"], new, start=2)
        batch(two["group"], new)
        get_one(two["first"], new[0])
        outcome["price_pages"] = mixed(head + tail, current)
        outcome["id_pages"] = mixed(rows[:100] + last, new)
    else:
        check("changed" not in record and not after["price"])
    return outcome


def grade(data):
    exact(data["orders"], {"count": 0})
    exact(
        data["versions"],
        {
            "database": "11.8.6",
            "db_schema": "11.4.1",
            "php": "8.5.4",
            "timezone": "UTC",
            "woocommerce": "11.4.1",
            "wordpress": "7.2",
        },
    )
    check(tuple(r["size"] for r in data["groups"]) == SIZES)
    all_ids = [i for r in data["groups"] for i in (r["parent"], *r["ids"])]
    check(len(set(all_ids)) == len(all_ids))
    return [audit(r) for r in data["groups"]]


def reproduce(fresh, saved):
    grade(fresh)
    grade(saved)

    def stable(o):
        if type(o) is dict:
            return {
                k: stable(v) for k, v in o.items() if k not in ("startup", "queries")
            }
        if type(o) is list:
            return [stable(v) for v in o]
        return o

    exact(stable(fresh), stable(saved))
    print("All projections and sizes matched. Exact query counts:", fresh == saved)


if __name__ == "__main__":
    for result in grade(json.loads(OUT.read_bytes())):
        print(json.dumps(result))
