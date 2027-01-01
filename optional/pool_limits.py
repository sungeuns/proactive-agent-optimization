"""Expected personal confirmations under explicit two-zone assumptions only."""

import json
from fractions import Fraction as F
from itertools import product

from pao.core import require

from .woo import pool_trial as lab
from .woo.zone_coupon import REPORT, check

RESULT = lab.ROOT / "results/pool-limits.json"


def outcomes(k, rare, reversal, mismatch):
    """One zone qualifies. An unrelated public test may misclassify that zone."""
    require(type(k) is int and 2 <= k <= lab.N and k % 2 == 0)
    require(all(isinstance(v, F) and 0 <= v <= 1 for v in (rare, reversal, mismatch)))
    require(k <= lab.N * min(rare, 1 - rare))
    return {
        "first": k * rare,
        "balanced": F(k, 2),
        "terms": k * (1 - reversal),
        "sample": (k - 1) * (1 - mismatch),
        "break_even": F(1, k) + F(k - 1, k) * mismatch,
    }


def counterexample():
    # A previously recorded store, no reuse of a customer's current cart.
    history = json.loads(REPORT.read_bytes())
    require(history["orders"] == 0)
    relevant = []
    for row in history["observations"]:
        doc = row["public"]
        if (
            doc["price"] != 100000
            or not doc["zones"]["JP"]["before_coupon"]
            or doc["zones"]["KR"]["before_coupon"]
        ):
            continue
        for z in lab.COUNTRIES:
            for coupon in ("save10", "none"):
                check(row["carts"][z][coupon], 100000, doc["zones"][z], coupon)
        relevant.append(row["carts"])
    require(len(relevant) == 1)
    carts = relevant[0]
    out = {}
    for coupon in ("save10", "none"):
        amount = carts["KR"][coupon]["total"]
        (target,) = lab.prioritize(["KR"], {"KR": amount})
        delivered = carts[target]["save10"]["total"]
        out[coupon] = {
            "test_total": amount,
            "chosen": target,
            "user_total": delivered,
            "accepted_of_7": 7 if delivered <= lab.CEILING else 0,
        }
    return out


def run():
    rows = []
    for k, share, wrong, mismatch in product(
        (4, 8, 12, 32, 100),
        (1, 10, 100, 500, 900),
        (0, 5, 10, 25, 50, 100),
        (0, 5, 10, 25, 50),
    ):
        r = outcomes(k, F(share, 1000), F(wrong, 100), F(mismatch, 100))
        require((r["sample"] > r["terms"]) == (F(wrong, 100) > r["break_even"]))
        rows.append([k, share, wrong, mismatch, *(str(v) for v in r.values())])
    return {
        "fields": [
            "checks",
            "eligible_per_mille",
            "reversal_pct",
            "sample_error_pct",
            "random",
            "equal",
            "announcement",
            "one_sample",
            "break_even_fraction",
        ],
        "cart_mismatch": counterexample(),
        "scenarios": rows,
    }


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--measure", action="store_true")
    args = p.parse_args()
    result = run()
    blob = (json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n").encode()
    if args.measure:
        with RESULT.open("xb") as f:
            f.write(blob)
    require(blob == RESULT.read_bytes())
    print(len(result["scenarios"]), result["cart_mismatch"])
