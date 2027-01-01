"""Independent checks of a private WooCommerce listing and fresh cart experiment."""

import argparse
import collections
import hashlib
import json
import statistics
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/catch-renew-chain-woo-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-chain-woo.json"
PIN = "012be189bd17f3a416b0f9e03e9088b322da586f2639c2ff0a0f70b88428d2bb"
SOURCES = {
    PLAN: "43b39bdc779e4f751797d9518b2541ebe7e26a2924e66185b8e32799818442bf",
    ROOT
    / "optional/catch_renew_chain_woo.php": "fa50689a8a9241e25b4535e0c544bde4d87429d58652594e2eb550fb6209f11b",
    ROOT
    / "optional/catch_renew_chain_woo_live.py": "836e3c69e001e413a2a05c30ec6de5bdcd4941c2f5cbba5373eaf909e1660fcc",
    ROOT
    / "optional/catch_renew_chain_woo_run.sh": "4ea01dcf7748eb1e0cb87a658a1c95658c32ca8e51a23f818e4b9e547b3ce14b",
    ROOT
    / "optional/catch_renew_clerk.php": "8ec7f56b53ed7b6dbd7681bb30be1e0d75e2c225569686cbf2f683ad5ff5e2c1",
    ROOT
    / "optional/catch_renew_clerk_live.py": "338f786323624b4e5696dabf3a36d9cc61a09bc8a21d16fad8e74700224baf3e",
    ROOT
    / "optional/woo/bootstrap.php": "eb4f069eff59f13156286da29f6911f8f727d8ac92c7a3b5dd91122f9755073a",
    ROOT
    / "optional/woo/patch.php": "4d532843fbf3385ae7269f1042e90312ed60a79668e256b4432e523629b34898",
    ROOT
    / "optional/woo/runtime.py": "42516db69d23da83839241bdc8bf87dd118f81436f5ac649769f1cc2c3cbb18c",
}
SCOPE = {"sku": "Mug", "zone": "63122", "currency": "KRW"}


def need(ok):
    if not ok:
        raise ValueError("unexpected WooCommerce chain observation")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def page_price(html):
    """Read only this fixture's exact, entity-encoded standalone templates."""
    need(type(html) is str and len(html) < 1600 and "<!" not in html)
    try:
        root = ET.fromstring(f"<article>{html}</article>")
    except ET.ParseError as e:
        raise ValueError("unexpected markup") from e
    need([e.tag for e in root] == ["h1", "p", "p"])
    title, price, stock = root
    need(title.text == "Mug" and title.get("class") == "product_title entry-title")
    need(stock.get("class") == "stock in-stock" and stock.text == "1 in stock")
    need(price.get("class") == "price")
    sale = price.find("ins") is not None
    need(
        [e.tag for e in price] == (["del", "span", "ins", "span"] if sale else ["span"])
    )
    nodes = price.findall(".//bdi")
    need(len(nodes) == 1 + int(sale))
    amounts = []
    for node in nodes:
        need(len(node) == 1 and node[0].tag == "span" and node[0].text == "₩")
        digits = node[0].tail
        need(digits and digits.replace(",", "").isdigit())
        amount = int(digits.replace(",", ""))
        need(f"{amount:,}" == digits)
        amounts.append(amount)
    need(amounts[0] == 120000)
    if sale:
        need(price.find("ins/span/bdi") is nodes[-1] and amounts[-1] < 120000)
        need(price[-1].text == f"Current price is: ₩{amounts[-1]:,}.")
    return amounts[-1]


def offer_price(product):
    need(product["@type"] == "Product" and product["name"] == product["sku"] == "Mug")
    need(len(product["offers"]) == 1)
    offer = product["offers"][0]
    need(
        offer["@type"] == "Offer"
        and offer["availability"] == "https://schema.org/InStock"
    )
    need(
        offer["priceCurrency"] == "KRW"
        and type(offer["price"]) is str
        and offer["price"].isdigit()
    )
    need(offer["priceSpecification"][0]["price"] == offer["price"])
    need(
        [d["shippingDestination"][0]["postalCode"] for d in offer["shippingDetails"]]
        == [["63122"], ["04524"]]
    )
    need(all("shippingRate" not in d for d in offer["shippingDetails"]))
    return int(offer["price"])


def validate_listing(d, unit, fee):
    need(
        d
        == {
            **SCOPE,
            "unit": unit,
            "shipping": fee,
            "total": unit + fee,
            "html": d["html"],
            "offer": d["offer"],
            "at": d["at"],
        }
    )
    need(page_price(d["html"]) == unit == offer_price(d["offer"]))


def validate_cart(q, unit, fee):
    good = bool(unit)
    need(q["available"] is good and type(q["quantity"]) is int)
    need(
        q
        == {
            **SCOPE,
            "quantity": 1,
            "available": good,
            "status": 201 if good else 400,
            "unit": unit,
            "shipping": fee,
            "total": unit + fee,
            "at": q["at"],
        }
    )


def sequence(*stamps):
    need(all(type(t) is int and t > 0 for t in stamps))
    need(sorted(stamps) == list(stamps))


def decisions(rows, kind, local_fee):
    counts = collections.Counter()
    for row in rows:
        listing = row["listing"]
        unit = (
            page_price(listing["html"])
            if kind == "html"
            else offer_price(listing["offer"])
        )
        fee = listing["shipping"] if local_fee else 4000
        if unit + fee > 100000:
            counts["over"] += 1
            continue
        counts["attempts"] += 1
        cart = row["cart"]
        if not cart["available"]:
            counts["held"] += 1
        elif cart["total"] != unit + fee:
            counts["different"] += 1
        else:
            counts["same"] += 1
    return dict(counts)


def check(doc):
    need(
        doc["versions"]
        == {
            "database": "11.8.6",
            "db_schema": "11.4.1",
            "php": "8.5.4",
            "timezone": "Asia/Seoul",
            "woocommerce": "11.4.1",
            "wordpress": "7.2",
        }
    )
    rows = doc["rows"]
    need(len(rows) == 10 and len(doc["batches"]) == 3)
    units = [96000, 98000, 96000, 96000, 96000, 96000, 96000, 96000, 120000, 95000]
    fees = [5000 if i == 6 else 4000 for i in range(10)]
    previous = 1
    for i, row in enumerate(rows):
        listing, cart = row["listing"], row["cart"]
        validate_listing(listing, units[i], fees[i])
        later = {2: (96001, 4000), 3: (0, 0), 4: (0, 0), 7: (96000, 5000)}
        validate_cart(cart, *later.get(i, (units[i], fees[i])))
        mutates = i in (2, 3, 7)
        need((row["change"] is not None) == mutates)
        sequence(
            previous,
            row["at"],
            row["before"],
            listing["at"],
            row["sent"],
            *([row["change"]] if mutates else []),
            row["requested"],
            cart["at"],
            row["returned"],
        )
        previous = row["returned"]
    for field in ("html", "offer"):
        need(
            all(
                row["listing"][field] == rows[0]["listing"][field]
                for row in rows
                if row["listing"]["unit"] == 96000
            )
        )
        need(
            all(
                z["listing"][field] == doc["batches"][0]["listing"][field]
                for z in doc["batches"]
            )
        )
    batches = []
    for i, part in enumerate(doc["batches"]):
        validate_listing(part["listing"], 94000, 4000)
        need(len(part["carts"]) == 8)
        for cart in part["carts"]:
            sequence(
                previous,
                part["at"],
                part["listing"]["at"],
                part["begin"],
                cart["at"],
                part["end"],
            )
            validate_cart(cart, *((0, 0) if i == 1 else (94000, 4000)))
        previous = part["end"]
        batches.append(part["end"] - part["begin"])
    outcomes = {}
    for local, name in [(False, "remembered"), (True, "current")]:
        outcomes[name] = decisions(rows, "html", local)
        need(outcomes[name] == decisions(rows, "json", local))

    def stats(a, b):
        times = [r[b] - r[a] for r in rows]
        return [min(times), statistics.median(times), max(times)]

    return {
        "checks": 34,
        "serial": outcomes,
        "read_ms": stats("before", "sent"),
        "quote_ms": stats("requested", "returned"),
        "batches_ms": batches,
    }


def verified():
    need(
        digest(OUT) == PIN and all(digest(path) == pin for path, pin in SOURCES.items())
    )
    doc = json.loads(OUT.read_bytes())
    check(doc)
    return doc


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--trial", type=Path)
    args = parser.parse_args()
    stored = verified()
    print(check(json.loads(args.trial.read_bytes()) if args.trial else stored))


if __name__ == "__main__":
    main()
