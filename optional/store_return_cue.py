"""One isolated hashtag cue in a real, manager-updated product description."""

import argparse
import json
import re

from tools import sale_card as card

from .store_return import REPORT, check, feed, markup, read_product, terms
from .woo.runtime import store

OUT = REPORT.with_name("store-return-cue.json")
SKU = "P-BOTH"


def cue():
    return card.render(terms(SKU, "joint"), "plain").replace(
        "행사 <span>", "행사 #<span>"
    )


def measure():
    with store(zone="Asia/Seoul", bytecode=True) as ask:
        ids = ask(
            "seed",
            items=[{"sku": k, "price": 150000} for k in (SKU, "UTC")],
            threshold=90000,
        )["ids"]
        setup = ask("store_return", op="setup")
        ask(
            "store_return",
            op="edit",
            editor="manager",
            stage="initial",
            cards={SKU: markup(SKU, "initial")},
        )
        write = ask(
            "store_return",
            op="edit",
            editor="manager",
            stage="joint",
            cards={SKU: cue()},
        )
        product, bodies = read_product(ask, SKU, ids[SKU])
        for mode in ("rss2", "atom"):
            _, entries = feed(ask, mode, None, required={SKU})
            pid, body, text = entries[SKU]
            check(pid == ids[SKU], "Wrong feed")
            bodies[mode] = body
            bodies[mode + "_summary"] = text
        return {
            "versions": ask("versions"),
            "orders": ask("orders")["count"],
            "setup": setup,
            "write": write,
            "source": cue(),
            "product": product,
            "bodies": bodies,
        }


def validate(r):
    check(
        not r["orders"]
        and r["source"] == cue()
        and r["write"]["identity"]
        == {"roles": ["shop_manager"], "filter": True, "unfiltered": False},
        "Wrong manager",
    )
    product = r["product"]
    check(
        product["visible_price"]
        == product["api_price"]
        == product["cart"]
        == product["offer_price"]
        == 96000,
        "Price drift",
    )
    plain = re.sub(r"<[^>]*>", "", r["source"])
    return {
        k: {
            "literal": v == r["source"],
            "same_html_trimmed": v.strip() == r["source"],
            "same_sentence": re.sub(r"<[^>]*>", "", v).strip() == plain,
            "hash_count": v.count("#"),
        }
        for k, v in r["bodies"].items()
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    data = measure() if args.measure else json.loads(OUT.read_bytes())
    summary = validate(data)
    if args.measure:
        data["summary"] = summary
        OUT.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
        )
    else:
        check(summary == data["summary"], "Changed evidence")
    print(summary)
