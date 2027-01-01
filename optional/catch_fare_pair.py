"""Post-hoc comparison with a strong two-quote control and actual receipt ages."""

import bisect
import json
import sys

from tools import offerwatch_catch_fare_cli as cli

from . import catch_fare_shop as shop

need, exact = shop.need, shop.exact
FILE = shop.FILE.with_name("catch-fare-pair.json")


def compare(items):
    names = sorted((item["unit"], sku) for sku, item in items.items())
    totals = {n: items[n]["unit"] + items[n]["fee"] for _, n in names}
    report = {
        k: 0
        for k in (
            "trials",
            "possible",
            "one_price",
            "two_price",
            "endpoints",
            "pair",
            "pair_checks",
            "two_price_checks",
            "gained",
            "lost",
            "both_fail",
        )
    }
    for start in range(len(names) - 1):
        for stop in range(start + 2, len(names) + 1):
            ordered = names[start:stop]
            truth = min(totals[s] for _, s in ordered)
            cheap = totals[ordered[0][1]]
            second = totals[ordered[1][1]]
            high = totals[ordered[-1][1]]
            # No measured fees enter the choice of which prices to check.
            for cap in range(89000, 99001, 100):
                count = bisect.bisect_right(ordered, (cap, "\uffff"))
                first = cheap <= cap
                chosen = cli.extremes(ordered, cap)
                if not count:
                    need(not chosen)
                else:
                    need(
                        chosen[0] == ordered[0][1]
                        and chosen[-1] == ordered[count - 1][1]
                    )
                extra = bool(count > 1 and not first)
                hit = first or (extra and totals[chosen[-1]] <= cap)
                two = first or (extra and second <= cap)
                need(hit == (truth <= cap))
                report["trials"] += 1
                report["possible"] += truth <= cap
                report["one_price"] += first
                report["two_price"] += two
                report["endpoints"] += first or high <= cap
                report["pair"] += hit
                report["pair_checks"] += bool(count) + extra
                report["two_price_checks"] += bool(count) + extra
                report["gained"] += hit and not two
                report["lost"] += two and not hit
                report["both_fail"] += not hit and not two
    return report


def measure():
    doc = json.loads(shop.FILE.read_bytes())
    exact(shop.verify(doc), doc["report"])
    ages = []
    prior = []
    counts = {}
    for row in doc["rounds"]:
        view = row["view"]
        level = str(row["level"])
        if level not in counts:
            items = shop.fare.snapshot(doc["seed"]["ids"], view["raw"].encode())
            counts[level] = compare(items)
            stats = doc["report"]["alternatives"][level]
            for label, key in (
                ("one_price", "cheap"),
                ("pair", "fee"),
                ("pair", "known_policy"),
                ("endpoints", "ends"),
                ("possible", "possible"),
                ("trials", "groups"),
            ):
                exact(counts[level][label], stats[key])
        current = row["full"]["bills"]
        if prior:
            gaps = [view["end"] - b["end"] for b in prior]
            required = shop.changed(doc["seed"]["ids"], view, prior)
            redo = [
                b["sku"]
                for age, b in zip(gaps, prior, strict=True)
                if age > 1000 or b["sku"] in required
            ]
            ages.append(
                {
                    "changed": len(required),
                    "age_min_ms": min(gaps),
                    "age_max_ms": max(gaps),
                    "already_expired": sum(age > 1000 for age in gaps),
                    "minimum_with_age": len(redo),
                }
            )
        prior = current
    return {
        "sources": [
            shop.batch.prev.trial.digest(p) for p in (__file__, cli.__file__, shop.FILE)
        ],
        "counts": counts,
        "age": ages,
    }


def main(args):
    need(args in ([], ["--measure"]))
    out = measure()
    if args:
        with FILE.open("xb") as f:
            f.write((shop.w.encode(out) + "\n").encode())
    exact(out, json.loads(FILE.read_bytes()))
    print(shop.w.encode(out))


if __name__ == "__main__":
    main(sys.argv[1:])
