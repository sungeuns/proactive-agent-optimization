"""Measure explicit shipping selections in a fresh, private WooCommerce lab."""

import argparse
import hashlib
import json
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import lantern_tag_local as reader

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/lantern-tag-rates.json"
ROUTE = """
if ($role==='tag_rates') {require __DIR__.'/../lantern_tag_rates.php';exit(1);}
"""


def pin(name):
    return hashlib.sha256((ROOT / name).read_bytes()).hexdigest()


def sources():
    return {
        name: pin(name)
        for name in [
            "research/lantern-tag-rates-plan.ko.md",
            "optional/lantern_tag_rates.php",
            "optional/lantern_tag_shop.py",
            "optional/lantern_tag.php",
            "optional/woo/fixture.php",
            "woocommerce/offerwatch-tag/offerwatch-tag.php",
            "woocommerce/offerwatch-tag/card.php",
            "results/measured/lantern-tag.json",
        ]
    }


def check(ok):
    if not ok:
        raise ValueError("Unexpected delivery evidence")


def rules(n):
    if n in (7, 8, 9, 10, 11, 12, 13, 14, 15, 16):
        return 3000, 99999 if n % 2 == 0 else 100000
    if n in (4, 21, 22, 23, 24):
        return 3000, 100000
    if n in (17, 18):
        return 0, 120000
    if n in (19, 20):
        return 2500, 120000
    return {1: (3000, 100001), 2: (1, 120000), 3: (2501, 120000)}.get(n, (3000, 120000))


def collect():
    from . import lantern_tag_shop as shop

    base = shop.base
    rt = base.woo.runtime
    database = rt.database

    @contextmanager
    def disk(dest, location, exe, env):
        with tempfile.TemporaryDirectory(
            dir=ROOT / "artifacts", prefix="rate-tmp-"
        ) as tmp:
            (dest / "db").symlink_to(tmp, target_is_directory=True)
            with database(dest, location, exe, dict(env, TMPDIR=tmp)) as password:
                yield password

    with (
        patch.object(rt, "database", disk),
        shop.install(),
        patch.object(base.woo, "ROLE", ROUTE + shop.old.shared.ROUTE + base.woo.ROLE),
        patch.object(base.woo, "PRICES", shop.PRICES),
        base.woo.shop() as (ask, _, _),
    ):
        doc = {
            "sources": sources(),
            "plugin": ask("tag", op="activate"),
            "versions": ask("versions"),
            "rows": [],
        }
        until = shop.now() // 1000 + 3600

        def take(n, mode, rule):
            cost, threshold = rule
            row = {
                "n": n,
                "mode": mode,
                "terms": ask("terms", cost=cost, threshold=threshold),
            }
            if n >= 25:
                row["sale"] = ask("tag", op="price", id=n + 9, on=True)
            page = ask("tag", op="page", id=n + 9, card=True, until=until)
            check(len(page["html"].encode()) < 1024)
            row["card"] = page["html"]
            row.update(ask("tag_rates", mode=mode, id=n + 9))
            if n >= 25:
                row["restored"] = ask("tag", op="price", id=n + 9, on=False)
            doc["rows"].append(row)

        for n in range(1, 27):
            ask("terms", cost=3000, threshold=120000)
            prior = [ask("tag_rates", mode="standard", id=n + 9) for _ in range(2)]
            take(n, "standard", rules(n))
            doc["rows"][-1]["prior"] = prior
        for kind, cases in [
            ("deferred", [("deferred", 120000)]),
            ("both", [("paid", 100000), ("free", 100000)]),
            ("remove", [("standard", 120000), ("standard", 100000)]),
        ]:
            check(ask("tag_rates", mode="settings", kind=kind) == {"kind": kind})
            for mode, threshold in cases:
                take(1, mode, (3000, threshold))
        doc["orders"] = ask("orders")
        return doc


def selected(cart):
    if (
        not cart["address_matches"]
        or cart["needs_shipping"] is not True
        or cart["has_calculated_shipping"] is not True
        or cart["errors"]
        or len(cart["packages"]) != 1
    ):
        return None
    rates = [r for r in cart["packages"][0]["rates"] if r["selected"] is True]
    if len(rates) != 1:
        return None
    chosen = rates[0]
    t = cart["totals"]
    check(
        chosen["currency_code"] == t["currency_code"] == "KRW"
        and chosen["currency_minor_unit"] == t["currency_minor_unit"] == 0
    )
    check(
        chosen["price"] == t["total_shipping"]
        and chosen["taxes"] == t["total_tax"] == t["total_fees"] == "0"
    )
    check(str(int(cart["unit"]) + int(chosen["price"])) == t["total_price"])
    check(chosen["rate_id"].startswith(chosen["method_id"] + ":"))
    return chosen["method_id"], int(chosen["price"])


def compare(doc):
    original = json.loads((ROOT / "results/measured/lantern-tag.json").read_bytes())[
        "cases"
    ][0]
    totals = {}
    for i, batch in enumerate(original["reads"]):
        row = doc["rows"][i // 3]
        check(batch["sku"] == f"LOC{row['n']:02d}")
        current = row["prior"][i % 3] if i % 3 < 2 else row
        for entry in batch["users"]:
            key = entry["db"]["key"].split("-")[0]
            p = batch["pages"][entry["view"]][1]
            data = totals.setdefault(
                key,
                {
                    "pages": 0,
                    "cart_count": 0,
                    "raw": 0,
                    "gzip": 0,
                    "cart_raw": 0,
                    "cart_gzip": 0,
                },
            )
            data["pages"] += 1
            data["raw"] += p["bytes"]
            data["gzip"] += p["gzip"]
            if "cart" in entry:
                actual = entry["cart"][1]
                now = current["after"]
                check(
                    (actual["sku"], actual["unit"], actual["shipping"], actual["total"])
                    == (
                        now["sku"],
                        int(now["unit"]),
                        int(now["totals"]["total_shipping"]),
                        int(now["totals"]["total_price"]),
                    )
                )
                data["cart_count"] += 1
                for _, raw, gzip in current["sizes"]:
                    data["cart_raw"] += raw
                    data["cart_gzip"] += gzip
                    data["raw"] += raw
                    data["gzip"] += gzip
    return totals


def receipt(record, n, unit):
    rows = record["sizes"]
    paths = ["", "/update-customer", "/add-item"]
    if record.get("mode") == "deferred":
        paths.pop(1)
    if "before" in record:
        paths.append("/select-shipping-rate")
    check([r[0] for r in rows] == paths)
    check(all(type(a) is type(b) is int and 0 < b < a < 50000 for _, a, b in rows))
    cart = record["after"]
    check(
        cart["sku"] == f"LOC{n:02d}"
        and cart["id"] == n + 9
        and cart["quantity"] == 1
        and cart["unit"] == str(unit)
    )
    return selected(cart)


def verify(doc):
    check(doc["sources"] == sources() and doc["orders"] == {"count": 0})
    check(
        doc["plugin"] == {"enabled": True, "theme": "ipsum"}
        and doc["versions"]["woocommerce"] == "11.4.1"
    )
    rows = doc["rows"]
    check(len(rows) == 31)
    for n, row in enumerate(rows[:26], 1):
        check(row["n"] == n and row["mode"] == "standard" and len(row["prior"]) == 2)
        base = 97500 if n in (3, 19, 20) else 100000
        for previous in row["prior"]:
            check(receipt(previous, n, base) == ("flat_rate", 3000))
        unit = 97000 if n >= 25 else base
        if n >= 25:
            check(row["sale"] == {"price": unit} and row["restored"] == {"price": base})
        cost, threshold = rules(n)
        check(
            row["terms"] == {"fee": cost, "minimum": threshold, "before_coupon": False}
        )
        method, fee = ("free_shipping", 0) if unit >= threshold else ("flat_rate", cost)
        check(receipt(row, n, unit) == (method, fee))
        sku = f"LOC{n:02d}"
        check(
            reader.read_card(row["card"].encode(), sku)
            == {"sku": sku, "unit": unit, "shipping": fee, "total": unit + fee}
        )
    return compare(doc)


PIN = "1b01c1a39127c55d7444b14f6b6f025459aa5b56b365d254235d74de5c3ce374"


def audit(doc):
    computed = verify(doc)
    check(doc["combined"] == computed)
    deferred, paid, free, missing, restored = doc["rows"][26:]
    check(
        [r["mode"] for r in doc["rows"][26:]]
        == ["deferred", "paid", "free", "standard", "standard"]
    )
    check(receipt(deferred, 1, 100000) is None)
    check(
        deferred["after"]["has_calculated_shipping"] is False
        and deferred["after"]["totals"]["total_shipping"] is None
    )
    check(reader.read_card(deferred["card"].encode(), "LOC01")["total"] == 103000)
    for row, target in [(paid, ("flat_rate", 3000)), (free, ("free_shipping", 0))]:
        check(not row["card"] and selected(row["before"]) == ("free_shipping", 0))
        check(
            receipt(row, 1, 100000) == target
            and len(row["after"]["packages"][0]["rates"]) == 2
        )
    check(not missing["card"] and receipt(missing, 1, 100000) is None)
    check(missing["after"]["packages"] == [{"id": 0, "rates": []}])
    check(receipt(restored, 1, 100000) == ("free_shipping", 0))
    check(reader.read_card(restored["card"].encode(), "LOC01")["total"] == 100000)
    for row in (missing, restored):
        cart = row["after"]
        check(
            cart["has_calculated_shipping"] is True
            and cart["totals"]["total_shipping"] == "0"
            and cart["totals"]["total_price"] == "100000"
        )
    return computed


def load():
    check(pin(OUT) == PIN)
    return json.loads(OUT.read_bytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", type=Path)
    args = parser.parse_args()
    if args.measure:
        if args.measure.exists():
            parser.error("Supply a new destination")
        data = collect()
        data["combined"] = verify(data)
        audit(data)
        with args.measure.open("x") as f:
            f.write(
                json.dumps(
                    data, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                )
                + "\n"
            )
    else:
        data = load()
    print(json.dumps(audit(data), indent=2))
