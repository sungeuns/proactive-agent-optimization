"""Is a single bit saying free delivery expanded sufficient to allocate two checks?"""

import argparse
import json
from itertools import permutations, product

from pao.core import require
from tools.basket_choice import estimate, verify_quote

from .woo import runtime
from .woo.change_trial import OFFSET

REPORT = runtime.ROOT / "results/change-controls.json"
RULES = [
    (110000, False),
    *product((89999, 90000, 90001, 95000, 99999, 100000, 100001), (False, True)),
]
COUPONS = (1, 10000)
PLANS = ("any", "first_last", "last_two", "lower", "expand", "candidate", "wrong")


def cap(minimum, before):
    if minimum > 100000:
        return -1
    return 99999 if before else 100000 - minimum


def replay_mail(rows):
    """Known rule at enrollment. Use only received changes, no revisions from the future."""
    counts = {"checks": 0, "hits": 0, "eligible": 0}
    for r in rows:
        events = r["readings"][1 - r["typed"]]["events"]
        records = sorted(
            (x["read"], x["change"]["rev"], x["change"])
            for x in events
            if "change" in x
        )
        prev, rev = 0, 0
        _, first, _, lag, _ = r["case"]
        counts["eligible"] += int(lag is not None and r["revoked"] is None)
        budget = 2
        for t in range(10):
            at = t * 1000 + OFFSET
            if not budget or (r["revoked"] is not None and at >= r["revoked"]):
                break
            earlier = [(v, e) for read, v, e in records if read <= at and v > rev]
            if not earlier:
                continue
            rev, latest = max(earlier, key=lambda item: item[0])
            old = prev
            prev = cap(latest["minimum"], latest["basis"] == "before")
            if prev <= old:
                continue
            budget -= 1
            counts["checks"] += 1
            if first <= t < first + 5 and r["controls"][t - first]["total"] <= 100000:
                counts["hits"] += 1
                break
    return counts


def run():
    with runtime.store(zone="UTC", bytecode=True) as ask:
        pid = ask("seed", items=[{"sku": "UTC", "price": 100000}])["ids"]["UTC"]
        rows = []
        for minimum, before in RULES:
            rule = ask("terms", threshold=minimum, before_coupon=before)
            quotes = [ask("rest", id=pid, coupon=token) for token in ("one", "save10")]
            rows.append({"rule": rule, "quotes": quotes})
        return {
            "rows": rows,
            "versions": ask("versions"),
            "orders": ask("orders")["count"],
        }


def check(doc):
    require(doc["orders"] == 0 and len(doc["rows"]) == len(RULES))
    for row, (minimum, before) in zip(doc["rows"], RULES, strict=True):
        require(
            row["rule"] == {"before_coupon": before, "minimum": minimum, "fee": 15000}
        )
        for d, q in zip(COUPONS, row["quotes"], strict=True):
            _, value = verify_quote(q, "UTC", 100000, d, "required")
            require(value == estimate(100000, d, row["rule"])["use"])
            require((value <= 100000) == (d <= cap(minimum, before)))
    return doc["rows"]


def attempts(key, sequence, discount):
    old = 0
    for t, index in enumerate(sequence):
        minimum, before = RULES[index]
        last, was = RULES[old]
        old = index
        if key == "any" or (
            key == "first_last"
            and t != 1
            or key == "last_two"
            and t != 0
            or key == "lower"
            and (minimum < last or before and not was)
            or key == "expand"
            and cap(minimum, before) > cap(last, was)
            or key == "candidate"
            and cap(minimum, before) >= discount
            or key == "wrong"
            and cap(minimum, before) >= 10001 - discount
        ):
            yield index


def compare(rows):
    reports = {}
    for buyer, discount in enumerate(COUPONS):
        correct = {
            i for i, r in enumerate(rows) if r["quotes"][buyer]["total"] <= 100000
        }
        require(0 not in correct)
        paths = list(permutations(range(1, len(RULES)), 3))
        results = {
            "eligible": sum(not correct.isdisjoint(seq) for seq in paths),
            "total": len(paths),
        }
        for key in PLANS:
            hits = spent = 0
            for seq in paths:
                for i in list(attempts(key, seq, discount))[:2]:
                    spent += 1
                    if i in correct:
                        hits += 1
                        break
            results[key] = [hits, spent]
        reports[discount] = results
    return reports


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    args = cli.parse_args()
    if args.measure:
        require(not REPORT.exists())
        data = run()
        check(data)
        with REPORT.open("x") as out:
            out.write(json.dumps(data, sort_keys=True, indent=2) + "\n")
    print(compare(check(json.loads(REPORT.read_bytes()))))
    from .change_evidence import trial, verify

    if trial.OUT.exists():
        records = verify(json.loads(trial.OUT.read_bytes()))
        print(replay_mail(records[:16]), replay_mail(records[16:]))
