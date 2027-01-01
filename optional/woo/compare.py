"""Pair two guest-cart paths with equal-content Chromium reads of seller terms."""

import argparse
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAB = ROOT / "artifacts/woo"
REPORT = ROOT / "results/woo-carts.json"
CEILING = 100000
SHARED = [
    "status",
    "total",
    "discount",
    "shipping",
    "tax",
    "count",
    "currency",
    "decimals",
    "coupon_applied",
]
POLICIES = ("item", "schema", "net", "narrow_a", "narrow_b", "broad_a", "broad_b")


def trial(item):
    return {k: item[k] for k in ("sku", "coupon", "terms")}


def browser(cart):
    payload = {
        "conditions": [trial(x) for x in cart["cases"]],
        "pages": cart["pages"],
    }
    proc = subprocess.run(
        ["node", Path(__file__).with_name("read.cjs")],
        input=json.dumps(payload).encode(),
        capture_output=True,
        check=False,
        timeout=120,
    )
    if proc.returncode:
        raise RuntimeError(proc.stderr.decode()[-1800:])
    return json.loads(proc.stdout)


def agrees(a, b):
    if a["status"] != b["status"]:
        return False
    if a["status"] != "ready":
        return a["total"] is None and b["total"] is None
    return all(a[k] == b[k] for k in SHARED)


def grade(truth, guess):
    if guess is None or guess > CEILING:
        return "miss" if truth <= CEILING else "quiet"
    return "hit" if guess == truth else "wrong"


def summarize(rows):
    out = {"pairs": len(rows), "eligible": sum(row["total"] <= CEILING for row in rows)}
    for policy in POLICIES:
        counts = {
            "hit": 0,
            "wrong": 0,
            "miss": 0,
            "quiet": 0,
            "unknown": 0,
            "wrong_above_limit": 0,
        }
        for row in rows:
            cost, guess = row["total"], row["guess"][policy]
            label = grade(cost, guess)
            counts[label] += 1
            counts["unknown"] += int(guess is None)
            counts["wrong_above_limit"] += int(label == "wrong" and cost > CEILING)
        out[policy] = counts
    for reader in ("narrow", "broad"):
        paired = {"both": 0, "a_only": 0, "b_only": 0, "neither": 0}
        for row in rows:
            truth = row["total"]
            if truth > CEILING:
                continue
            a, b = [
                grade(truth, row["guess"][reader + "_" + arm]) == "hit" for arm in "ab"
            ]
            key = ("both" if b else "a_only") if a else ("b_only" if b else "neither")
            paired[key] += 1
        out[reader + "_eligible"] = paired
    return out


def public_prices(pages):
    observations = {}
    for p in pages:
        sku = p["sku"]
        offers = p["schema"]["offers"]
        if sku != p["schema"]["sku"] or len(offers) != 1:
            raise ValueError("Unexpected public Offer")
        offer = offers[0]
        missing = {"validFrom", "validThrough"} - offer.keys()
        observations[sku] = {
            "type": offer["@type"],
            "in_stock": p["stock"],
            "price": int(offer.get("price", 0)) or None,
            "low": int(offer.get("lowPrice", 0)) or None,
            "currency": offer["priceCurrency"],
            "both_times": not missing,
            "shipping_rate": any(
                "shippingRate" in d for d in offer.get("shippingDetails", [])
            ),
        }
    return observations


def compare(cart, rest, reads):
    from .gate import replay

    if (
        cart["pages"] != rest["pages"]
        or cart["versions"] != rest["versions"]
        or cart["orders"]
        or rest["orders"]
    ):
        raise ValueError("Different stores or unexpected order")
    if (
        len(cart["cases"]) != 40
        or len(rest["cases"]) != 40
        or len(reads["rows"]) != 80
        or len(cart["controls"]) != 17
        or len(rest["controls"]) != 15
    ):
        raise ValueError("Panel incomplete")
    if not all(agrees(cart["controls"][k], r) for k, r in rest["controls"].items()):
        raise ValueError("Control disagreement")
    paired = []
    for i, (a, b) in enumerate(zip(cart["cases"], rest["cases"], strict=True)):
        q = a["cart"]
        if (
            trial(a) != trial(b)
            or q["status"] != "ready"
            or not agrees(q, b["cart"])
            or a["sku"] != b["cart"]["sku"]
            or q["currency"] != "KRW"
            or q["count"] != 1
            or q["discount"] != a["coupon"]
            or not q["stock"]
        ):
            raise ValueError("Ineligible sample or different cart results")
        for j in (0, 1):
            read = reads["rows"][i * 2 + j]
            if (
                read["sku"] != a["sku"]
                or read["style"] != j
                or read["price"] != q["subtotal"]
                or read["schema"] != read["price"]
            ):
                raise ValueError("Unexpected product or price")
            guess = {
                "item": read["price"],
                "schema": read["schema"],
                "net": read["price"] - a["coupon"],
            }
            for name in ("narrow", "broad"):
                guess[name + "_a"], guess[name + "_b"] = read[name]
            paired.append(
                trial(a)
                | {
                    "style": j,
                    "item": q["subtotal"],
                    "total": q["total"],
                    "shipping": q["shipping"],
                    "guest_api_total": b["cart"]["total"],
                    "guess": guess,
                }
            )
    return {
        "engine": {
            k: cart["versions"][k] for k in ("wordpress", "woocommerce", "timezone")
        },
        "orders": 0,
        "ceiling": CEILING,
        "currency": "KRW",
        "cart_matches": len(cart["cases"]),
        "control_matches": len(rest["controls"]),
        "rejected_bad_inputs": reads["rejected"],
        "controls": {"cart": cart["controls"], "rest": rest["controls"]},
        "gate": replay(cart["controls"]),
        "public": public_prices(cart["pages"]),
        "all": summarize(paired),
        "styles": [summarize([r for r in paired if r["style"] == j]) for j in (0, 1)],
        "paired": paired,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--save", action="store_true")
    args = parser.parse_args()
    a, b = [
        json.loads((LAB / f"{route}.json").read_bytes()) for route in ("cart", "rest")
    ]
    report = compare(a, b, browser(a))
    output = json.dumps(report, sort_keys=True, indent=2) + "\n"
    if args.save:
        REPORT.write_text(output, encoding="utf8")
    elif REPORT.read_text(encoding="utf8") != output:
        raise SystemExit("Cart comparison results changed")
    print(json.dumps(report["all"]))
