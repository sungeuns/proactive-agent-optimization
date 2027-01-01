"""Find the least fixed-cart coupon that still works after shipping is recalculated."""

import argparse
import json
import sys

from . import offerwatch_renew_firstcover as shipping

need, number = shipping.need, shipping.book.number


def price(subtotal, threshold, fee, before, coupon):
    basis = subtotal if before else subtotal - coupon
    return subtotal - coupon + (0 if basis >= threshold else fee)


def compare(subtotal, threshold, fee, before, quote=110000, cap=5000):
    for x in (subtotal, threshold, quote):
        number(x, 10**10)
    for x in (fee, cap):
        number(x, 10**9, 0)
    need(type(before) is bool)
    cap = min(cap, subtotal)

    def offer(c):
        due = price(subtotal, threshold, fee, before, c)
        return {
            "coupon": c,
            "shipping": due - subtotal + c,
            "total": due,
            "within": due <= quote,
        }

    current = offer(0)["total"]
    # In each shipping regime the total decreases by exactly one per unit of coupon.
    boundaries = sorted({0, subtotal - quote, subtotal + fee - quote})
    candidates = [c for c in boundaries if 0 <= c <= cap and offer(c)["within"]]
    amounts = {
        "base": 0,
        "all": cap,
        "selected": cap if current > quote else 0,
        "gap": min(cap, max(current - quote, 0)),
        "least": candidates[0] if candidates else 0,
    }
    return {k: offer(v) for k, v in amounts.items()}


def main():
    if sys.argv[1:2] in (["-h"], ["--help"]):
        print(
            "Use coupon to compare fixed-cart discounts under different free shipping rules."
        )
    if sys.argv[1:2] != ["coupon"]:
        return shipping.main()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("coupon", choices=["coupon"])
    for name, value in (
        ("subtotal", 110001),
        ("threshold", 110001),
        ("fee", 3000),
        ("quote", 110000),
        ("cap", 5000),
    ):
        p.add_argument("--" + name, type=int, default=value)
    p.add_argument(
        "--before",
        action="store_true",
        help="Use the pre-discount amount to decide free shipping",
    )
    args = vars(p.parse_args())
    args.pop("coupon")
    try:
        print(json.dumps(compare(**args)))
    except ValueError:
        p.error("Amount outside supported range")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
