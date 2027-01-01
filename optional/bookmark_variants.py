"""A temporary CLI-only WooCommerce lab for exact saved options."""

import argparse
import json
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools.sale_times import require, unique

ROOT = Path(__file__).resolve().parents[1]
WOO = ROOT / "optional" / "woo"

PHP = Path(__file__).with_suffix(".php")
PLAN = ROOT / "research/bookmark-variants-plan.ko.md"
OUT = ROOT / "results/measured/bookmark-variants.json"
PIN = "1e807e533a9a39af4caac142ecf9ce07e212702d062934d602ffc34fce74eb8b"


@contextmanager
def shop():
    from .woo import runtime

    text = (WOO / "bootstrap.php").read_text()
    marker = "if ($role==='sale_card')"
    require(text.count(marker) == 1)
    include = (
        "if ($role==='bookmark_variants') { require "
        + json.dumps(str(PHP))
        + "; exit(1); }\n"
    )
    text = text.replace("__DIR__", json.dumps(str(runtime.HERE))).replace(
        marker, include + marker
    )
    with TemporaryDirectory(prefix="ow-bm-cli-") as folder:
        path = Path(folder)
        (path / "bootstrap.php").write_text(text)
        with patch.object(runtime, "HERE", path), runtime.store(bytecode=True) as ask:
            yield ask


STAGES = ("base", "shipping", "eligible", "empty", "changed", "moved", "pretty")


def sources():
    return {
        p.name: sha256(p.read_bytes()).hexdigest()
        for p in [
            PLAN,
            PHP,
            WOO / "fixture.php",
            WOO / "rest.php",
            WOO / "bootstrap.php",
        ]
    }


def measure():
    proof = sources()
    with shop() as ask:
        v = ask("versions")
        ids = ask("seed", items=[])["ids"]
        parent, child = ids["BED"], ids["BED-QUEEN"]

        def cart(key):
            return ask("rest", id=parent, variation_id=key)

        cases = {}
        for stage in STAGES:
            if stage != "base":
                require(
                    ask("bookmark_variants", op="update", stage=stage)
                    == {"updated": True}
                )
            row = ask("bookmark_variants", op="read")
            row["cart"] = cart(child)
            if stage == "base":
                row["wrongParent"] = ask(
                    "rest", id=ids["BED-SINGLE"], variation_id=child
                )
                row["sibling"] = cart(ids["BED-SINGLE"])
                row["king"] = cart(ids["BED-KING"])
            if stage == "changed":
                row["linkCart"] = cart(row["form"]["ids"][0])
            if stage == "moved":
                row["skuCart"] = cart(row["bySku"][0]["id"])
            cases[stage] = row
        return {
            "sources": proof,
            "versions": v,
            "ids": ids,
            "cases": cases,
            "orders": ask("orders")["count"],
        }


def quote(sku, unit):
    """A policy oracle for this fixed synthetic shop only."""
    shipping = 15000 if unit < 100000 else 0
    return {
        "status": "ready",
        "sku": sku,
        "currency": "KRW",
        "decimals": 0,
        "count": 1,
        "coupon_applied": False,
        "shipping": shipping,
        "tax": 0,
        "discount": 0,
        "total": unit + shipping,
    }


def accepts(row, ids):
    """Compare the chosen identity and one fresh quote under the fixture's policy.

    The two permalink layouts are independent visits. Neither is a redirect policy.
    """
    parent = row["parent"]
    child_id = ids["BED-QUEEN"]
    chosen = [
        v for v in row["children"] if v["id"] == child_id or v["sku"] == "BED-QUEEN"
    ]
    size = [{"name": "size", "value": "queen"}]
    matches = [
        v
        for v in parent["variations"]
        if v["id"] == child_id or v["attributes"] == size
    ]
    if len(chosen) != 1 or matches != [{"id": child_id, "attributes": size}]:
        return False
    child = chosen[0]
    links = {
        "http://offerwatch.invalid/?product=example-options": "&attribute_size=queen",
        "http://offerwatch.invalid/product/example-options/": "?attribute_size=queen",
    }
    url = parent["permalink"]
    prices = child["prices"]
    unit = prices["price"]
    return (
        (parent["id"], parent["sku"], parent["type"]) == (ids["BED"], "BED", "variable")
        and (child["id"], child["sku"], child["type"], child["parent"])
        == (child_id, "BED-QUEEN", "variation", parent["id"])
        and url in links
        and child["permalink"] == url + links[url]
        and child["is_purchasable"] is True
        and child["is_in_stock"] is True
        and child["is_on_backorder"] is False
        and prices["currency_code"] == "KRW"
        and prices["currency_minor_unit"] == 0
        and isinstance(unit, str)
        and 0 < len(unit) <= 12
        and unit.isascii()
        and unit.isdigit()
        and row["cart"] == quote("BED-QUEEN", int(unit))
        and row["cart"]["total"] <= 100000
    )


def check(data):
    require(data["orders"] == 0 and data["sources"] == sources())
    ids = data["ids"]
    require(ids == {"BED": 10, "BED-SINGLE": 11, "BED-QUEEN": 12, "BED-KING": 13})
    cases = data["cases"]
    require(set(cases) == set(STAGES))
    for name, row in cases.items():
        p = row["parent"]
        require(row["plain"] == [] and p["prices"]["price"] == "80000")
        require(
            p["prices"]["price_range"]
            == {"min_amount": "80000", "max_amount": "130000"}
        )
        require(
            (p["id"], p["sku"], p["type"], p["parent"]) == (10, "BED", "variable", 0)
        )
        sizes = ["single", "queen", "king"]
        skus = ["BED-SINGLE", "BED-QUEEN", "BED-KING"]
        if name == "changed":
            sizes[:2] = ["queen", "single"]
        if name == "moved":
            skus[:2] = ["BED-QUEEN", "BED-SINGLE"]
        unit = {"base": 120000, "shipping": 90000}.get(name, 85000)
        require(
            row["form"] == {"selected": "queen", "ids": [11 + sizes.index("queen")]}
        )
        require(
            row["direct"] == row["children"][1]
            and row["bySku"] == [row["children"][skus.index("BED-QUEEN")]]
        )
        require([v["id"] for v in row["children"]] == [11, 12, 13])
        require(row["links"] == [v["permalink"] for v in row["children"]])
        require(
            p["variations"]
            == [
                {"id": 11 + i, "attributes": [{"name": "size", "value": s}]}
                for i, s in enumerate(sizes)
            ]
        )
        link = "http://offerwatch.invalid/" + (
            "product/example-options/?"
            if name == "pretty"
            else "?product=example-options&"
        )
        require(p["permalink"] == link[:-1])
        for i, c in enumerate(row["children"]):
            require((c["type"], c["parent"], c["sku"]) == ("variation", 10, skus[i]))
            require(
                c["variation"] == "size: " + sizes[i]
                and c["attributes"] == []
                and c["variations"] == []
            )
            require(c["permalink"] == link + "attribute_size=" + sizes[i])
            require(
                c["prices"]
                == {
                    "price": str([80000, unit, 130000][i]),
                    "price_range": None,
                    "currency_code": "KRW",
                    "currency_minor_unit": 0,
                }
            )
            require(c["is_in_stock"] is (i == 0 or (i == 1 and name != "empty")))
            require(c["is_purchasable"] is True and c["is_on_backorder"] is False)
        if name == "empty":
            require(row["cart"] == cases["base"]["king"])
        else:
            require(row["cart"] == quote(skus[1], unit))
        require(accepts(row, ids) == (name in ("eligible", "pretty")))
    base = cases["base"]
    require(
        cases["changed"]["linkCart"] == base["sibling"] == quote("BED-SINGLE", 80000)
    )
    require(cases["moved"]["skuCart"] == quote("BED-QUEEN", 80000))
    for field, status in (
        ("king", "unavailable"),
        ("wrongParent", "invalid_variation"),
    ):
        c = base[field]
        require(c["status"] == status and c["total"] is None and c["count"] == 0)
    require(digest_payload(data) == PIN, "Measured fixture has changed.")


def digest_payload(data):

    return sha256(json.dumps(data, separators=(",", ":")).encode()).hexdigest()


def load():
    raw = OUT.read_bytes()
    require(sha256(raw).hexdigest() == PIN)
    data = json.loads(raw, object_pairs_hook=unique)
    check(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--measure",
        action="store_true",
        help="Run an isolated Woo fixture and compare it with the checked-in projection.",
    )
    args = parser.parse_args()
    data = load()
    if args.measure:
        check(measure())
    print(
        "7 states verified. Accepted at KRW 100,000:",
        ", ".join(k for k, row in data["cases"].items() if accepts(row, data["ids"])),
    )


if __name__ == "__main__":
    main()
