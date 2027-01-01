"""Replay sanitized WooCommerce REST observations without a server or PHP."""

import hashlib
import json
import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "catch-renew-firstpage-native"
RAW = ROOT / f"results/measured/{NAME}.json"
REPEAT = ROOT / f"results/measured/{NAME}-repeat.json"
OUT = ROOT / f"results/{NAME}.json"
PLAN = ROOT / f"research/{NAME}-plan.ko.md"
PHP = Path(__file__).with_suffix(".php")
LIVE = Path(__file__).with_name("catch_renew_firstpage_native_live.py")
PINS = {
    PLAN: "e4729b09d0d52e8e95505bb045709d3ca75e9a9de6d2b146743957158c5ad879",
    PHP: "cfe53393685691a3a3df9fc54d43b68cb522ea4c7d3398ccd4dc413752658ada",
    LIVE: "02c06ccd15dd212729013b0d02085fdc6fac9b5ec48eb60b12301627760b66fe",
    RAW: "4e5b2cab86a54106dfaa944aad1f194af07e76016faea1dad8a6b20f3e7af12a",
    REPEAT: "de0e1252b526ca80ef4bdee0ffe5bf88e2abec10605ecc958e159d61afcf7ab6",
}
FIELDS = "id,prices.price,prices.currency_code,prices.currency_minor_unit,on_sale,is_in_stock,is_purchasable"
ZONES = ("UTC", "Asia/Seoul", "America/New_York")


def need(condition):
    if not condition:
        raise ValueError("Inconsistent native Store API evidence")


def iso(t):
    return datetime.fromtimestamp(t, UTC).strftime("%Y-%m-%dT%H:%M:%S")


def scan(pages, *, size=100, full=False, **params):
    """Validate each independent page and reject shifts, holes and repeats."""
    need(isinstance(pages, list) and pages and 1 <= size <= 100)
    total = pages[0]["total"]
    need(type(total) is int and total >= 0)
    count = (total + size - 1) // size
    need(len(pages) == max(1, count))
    rows = {}
    for n, p in enumerate(pages, 1):
        query = dict(orderby="id", order="asc", per_page=size, page=n, **params)
        if not full:
            query["_fields"] = FIELDS
        need(p["status"] == 200 and p["query"] == query)
        need((p["total"], p["pages"], p["last"]) == (total, count, pages[0]["last"]))
        need(len(p["rows"]) == min(size, total - size * (n - 1)))
        need(re.fullmatch("[a-f0-9]{64}", p["sha256"]))
        need(all(type(p[k]) is int and p[k] > 0 for k in ("bytes", "gzip")))
        for key, price, sale in p["rows"]:
            need(type(key) is int and key > 0 and key not in rows)
            need(
                type(price) is int and 0 < price <= 100000 and sale is (price < 100000)
            )
            rows[key] = price
    need(list(rows) == sorted(rows))
    return rows


def cost(pages):
    return {
        "requests": len(pages),
        **{k: sum(p[k] for p in pages) for k in ("bytes", "gzip")},
    }


def evaluate(store):
    v = store["versions"]
    zone = v["timezone"]
    need(v["woocommerce"] == "11.4.1" and v["wordpress"] == "7.2" and zone in ZONES)
    ids = store["seed"]
    need(len(ids) == len(set(ids)) == 120 and ids == sorted(ids))
    initial = scan(store["before"])
    need(initial == dict.fromkeys(ids, 100000))
    race = store["race"]
    t = race["t"]
    a, b, c, d, e = ids[:5]
    edits = race["edits"]
    need(
        [r[:2] for r in edits]
        == [
            [b, 90000],
            [b, 70000],
            [c, 65000],
            [d, 60000],
            [e, 50000],
            [e, 100000],
            [a, 80000],
        ]
    )
    need(all(r[4] == "publish" for r in edits))
    need(all(r[2] == iso(t).replace("T", " ") for r in edits[:-1]))
    need(edits[-1][2] > edits[0][2])
    need(parsedate_to_datetime(race["first"]["last"]).timestamp() == t)
    need(race["first"]["rows"] == [[a, 100000, False], [b, 90000, True]])
    need(scan([race["flash"]], include=[e]) == {e: 50000})
    expected = {a: 80000, b: 70000, c: 65000, d: 60000, e: 100000}
    final = store["final"]
    snapshot = scan(final["full"], full=True)
    need(snapshot == scan(final["fields"]) == initial | expected)
    need(
        scan(final["active"], on_sale=True)
        == {k: v for k, v in expected.items() if v < 100000}
    )
    filters = {"date_column": "modified", "after": iso(t - 1) + "Z"}
    strict = scan(final["strict"], date_column="modified", after=iso(t) + "Z")
    need(strict == {a: 80000})
    need(scan(final["restart"], size=2, **filters) == expected)
    gmt = {}
    for name, stamp in (
        ("gmt_strict", iso(t) + "Z"),
        ("gmt_overlap", iso(t - 1) + "Z"),
        ("gmt_wall", iso(t - 1)),
    ):
        gmt[name] = scan(final[name], date_column="modified_gmt", after=stamp)
    need(gmt["gmt_wall"] == expected)
    for k, utc in (("gmt_strict", strict), ("gmt_overlap", expected)):
        need(
            gmt[k] == {"UTC": utc, "Asia/Seoul": {}, "America/New_York": snapshot}[zone]
        )
    moved = race["shift"]
    need([p["total"] for p in moved] == [4, 5, 5])
    need([p["pages"] for p in moved] == [2, 3, 3])
    seen = []
    for i, p in enumerate(moved, 1):
        need(
            p["status"] == 200
            and p["query"]
            == dict(
                filters, orderby="id", order="asc", page=i, per_page=2, _fields=FIELDS
            )
        )
        for key, price, sale in p["rows"]:
            need(price == expected[key] and sale is (price < 100000))
            seen.append(key)
    need(seen == [b, c, c, d, e])
    checked = confirmed(final["overlap"], final["confirm"], t)
    need(checked == expected and initial | checked == snapshot)
    # A moved page set cannot safely advance the cursor. A stable, complete retry works here.
    need(store["withdraw"][0] == a and store["withdraw"][4] == "draft")
    delta = scan(store["check"]["delta"], **filters)
    now = scan(store["check"]["fields"])
    need(delta == {k: v for k, v in expected.items() if k != a})
    need(now == {k: v for k, v in snapshot.items() if k != a})
    need((snapshot | delta).keys() - now.keys() == {a})
    costs = {
        k: cost(final[k])
        for k in ("full", "fields", "overlap", "active", "gmt_overlap", "strict")
    }
    costs["verified"] = cost(final["overlap"] + final["confirm"])
    costs["shift_and_restart"] = cost(moved + final["restart"])
    costs["cold_verified"] = cost(store["before"] + final["overlap"] + final["confirm"])
    costs["cold_fields"] = cost(store["before"] + final["fields"])

    def ratio(base, other):
        return {
            k: round(costs[base][k] / costs[other][k], 3) for k in ("bytes", "gzip")
        }

    return {
        "zone": zone,
        "catalog": len(ids),
        "touched": len(expected),
        "current_sale": len(final["active"][0]["rows"]),
        "strict": len(strict),
        "overlap": len(checked),
        "shift_duplicates": len(seen) - len(set(seen)),
        "shift_missing": len(set(expected) - set(seen)),
        "flash_recovered": checked[e] == 50000,
        "withdrawal_visible_in_delta": a in delta,
        "counts": {k: len(v) for k, v in gmt.items()},
        "cost": costs,
        "fields_over_verified": ratio("fields", "verified"),
        "full_over_verified": ratio("full", "verified"),
        "cold_ratio": ratio("cold_fields", "cold_verified"),
        "dispatches": len(store["before"])
        + len(moved)
        + 2
        + sum(len(x) for x in final.values())
        + sum(len(x) for x in store["check"].values()),
    }


def confirmed(first, second, cursor):
    """Only admit candidate updates on two consistent scans. No deletion inference."""
    params = {"date_column": "modified", "after": iso(cursor - 1) + "Z"}
    left, right = scan(first, **params), scan(second, **params)
    need(left == right and first[0]["last"] == second[0]["last"])
    need([p["sha256"] for p in first] == [p["sha256"] for p in second])
    need(parsedate_to_datetime(second[0]["last"]).timestamp() >= cursor)
    return right


def summary(rows):
    need([r["versions"]["timezone"] for r in rows] == list(ZONES))
    reports = [evaluate(row) for row in rows]
    return {
        "scope": "Synthetic simple products, internal REST dispatch, JSON body bytes only",
        "dispatches": sum(r["dispatches"] for r in reports),
        "stores": reports,
    }


def replay():
    for path, expected in PINS.items():
        need(hashlib.sha256(path.read_bytes()).hexdigest() == expected)
    original, repeat = (json.loads(path.read_bytes()) for path in (RAW, REPEAT))
    report = summary(original)
    need(summary(repeat) == report)
    need(max(x["race"]["t"] for x in original) < min(x["race"]["t"] for x in repeat))
    return {
        "evidence": [PINS[RAW], PINS[REPEAT]],
        "total_dispatches": 2 * report["dispatches"],
        "total_products_seeded": 2 * sum(row["catalog"] for row in report["stores"]),
        "per_run": report,
    }


def frozen():
    report = replay()
    need(report == json.loads(OUT.read_bytes()))
    return report


if __name__ == "__main__":
    print(json.dumps(frozen(), indent=2))
