"""Can the next issue still support an already displayed amount and deadline?"""

import argparse
import json
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from multiprocessing import get_context

from . import catch_renew_margin_data as source

data = source.data
OUT = data.ROOT / "results/catch-renew-correct-data.json"
PLAN = data.ROOT / "research/catch-renew-correct-data-plan.ko.md"
PLAN_PIN = "98830fe3e22c294b8af6104b35721e7745373492fa04f4b8c553207f78fe7934"
PIN = "41726aeb89c9567ec449e34d199e31886cbe95523adb3e468d90b1f54e65462c"
STATES = ("higher", "lower", "shorter", "same", "longer")
VARIANTS = ("standard", "tomorrow", "inclusive")


def need(ok):
    if not ok:
        raise ValueError("Inconsistent paired promotion records")


def board(entry, inclusive):
    day, stores, products = entry
    index = defaultdict(dict)
    for key, offers in products.items():
        rows = {o for o in offers if inclusive or day < o[3]}
        if rows:
            index[key[:2]][key[2]] = rows
    return day, stores, index


def shape():
    return Counter(
        dict.fromkeys(
            (
                "issued expired eligible missing_shop absent ambiguous ambiguous_cover "
                "absent_follow absent_return ambiguous_follow ambiguous_return unchanged_shop "
                + " ".join(
                    f"{state}_{kind}"
                    for state in STATES
                    for kind in ("same_id", "other_id")
                )
            ).split(),
            0,
        )
    )


def classify(old, new):
    price, _, _, end = old
    current, _, _, until = new
    if current != price:
        return "higher" if current > price else "lower"
    if until != end:
        return "shorter" if until < end else "longer"
    return "same"


def compare(before, after, later, inclusive=False):
    """Use the immediately following issue even if the branch is missing there."""
    day, _, first = before
    now, shops, second = after
    need(day < now and (later is None or now < later[0]))
    counts = shape()

    def within(when, end):
        return when < end or (inclusive and when == end)

    for shop, items in first.items():
        new = second.get(shop, {})
        changed = items != new
        for sku, rows in items.items():
            if len(rows) != 1:
                continue
            counts["issued"] += 1
            old = next(iter(rows))
            if not within(now, old[3]):
                counts["expired"] += 1
                continue
            counts["eligible"] += 1
            if shop not in shops:
                counts["missing_shop"] += 1
                continue
            candidates = new.get(sku, ())
            if len(candidates) == 1:
                current = next(iter(candidates))
                status = classify(old, current)
                identity = "same_id" if old[1] == current[1] else "other_id"
                counts[f"{status}_{identity}"] += 1
                if not changed:
                    counts["unchanged_shop"] += 1
                continue
            kind = "ambiguous" if candidates else "absent"
            counts[kind] += 1
            if any(classify(old, o) in ("same", "longer") for o in candidates):
                counts["ambiguous_cover"] += 1
            if later and within(later[0], old[3]) and shop in later[1]:
                counts[kind + "_follow"] += 1
                future = later[2].get(shop, {}).get(sku, ())
                if len(future) == 1 and classify(old, next(iter(future))) in (
                    "same",
                    "longer",
                ):
                    counts[kind + "_return"] += 1
    return counts


def score(series):
    result = {name: shape() for name in VARIANTS}
    for inclusive in (False, True):
        before, after = (board(obj, inclusive) for obj in series[:2])
        for i in range(2, len(series) + 1):
            later = board(series[i], inclusive) if i < len(series) else None
            stats = compare(before, after, later, inclusive)
            result["inclusive" if inclusive else "standard"].update(stats)
            if (
                not inclusive
                and (date.fromisoformat(after[0]) - date.fromisoformat(before[0])).days
                == 1
            ):
                result["tomorrow"].update(stats)
            before, after = after, later
    return result


def study(job):
    key, entries = job
    rows = source.load(entries)
    return key, score(rows)


def compute():
    tasks = [job for jobs in source.feeds().values() for job in jobs]
    with ProcessPoolExecutor(max_workers=2, mp_context=get_context("spawn")) as pool:
        by_period = dict(pool.map(study, tasks))
    aggregate = data.roll(by_period.values())
    return {
        "credit": {
            "source": data.SOURCE,
            "license": data.LICENSE,
            "author": "erlichsefi / Open Israeli Supermarkets",
            "changes": "Aggregate before-expiry notice comparisons across successive public issues. Noncommercial research only.",
        },
        "reference": data.REFERENCE,
        "plan": PLAN_PIN,
        "periods": by_period,
        "totals": aggregate,
        "methods": {mode: compare_rules(row) for mode, row in aggregate.items()},
    }


def compare_rules(row):
    """Count errors for each message contract. Do not resolve unknowns by fiat."""
    out = {}
    for contract in ("through", "exact"):
        backed = ("same", "longer") if contract == "through" else ("same",)
        groups = {
            "supported": 0,
            "revision": 0,
            "rules": {
                name: {"hide_supported": 0, "keep_revised": 0}
                for name in (
                    "on_issue",
                    "on_shop_change",
                    "product",
                    "id",
                    "price",
                    "covers",
                    "exact",
                )
            },
        }
        for label in STATES:
            for identity in ("same_id", "other_id"):
                n = row[f"{label}_{identity}"]
                supported = label in backed
                groups["supported" if supported else "revision"] += n
                keep = {
                    "on_issue": 0,
                    "on_shop_change": row["unchanged_shop"]
                    if label == "same" and identity == "same_id"
                    else 0,
                    "product": n,
                    "id": n if identity == "same_id" else 0,
                    "price": n if label in ("same", "shorter", "longer") else 0,
                    "covers": n if label in ("same", "longer") else 0,
                    "exact": n if label == "same" else 0,
                }
                for name, value in keep.items():
                    if supported:
                        groups["rules"][name]["hide_supported"] += n - value
                    else:
                        groups["rules"][name]["keep_revised"] += value
        out[contract] = groups
    return out


def check(row):
    need(set(row) == set(shape()))
    need(all(type(n) is int and n >= 0 for n in row.values()))
    need(row["issued"] == row["eligible"] + row["expired"])
    need(row["unchanged_shop"] <= row["same_same_id"])
    need(row["ambiguous_cover"] <= row["ambiguous"])
    for kind in ("absent", "ambiguous"):
        need(row[kind + "_return"] <= row[kind + "_follow"] <= row[kind])
    unknown = sum(row[k] for k in ("missing_shop", "absent", "ambiguous"))
    tables = compare_rules(row)
    for contract in ("through", "exact"):
        table = tables[contract]
        yes, no = table["supported"], table["revision"]
        need(row["eligible"] == yes + no + unknown)
        outcomes = table["rules"]
        need(outcomes["on_issue"]["hide_supported"] == yes)
        need(
            outcomes["on_shop_change"]["hide_supported"] == yes - row["unchanged_shop"]
        )
        need(outcomes["product"]["keep_revised"] == no)
        need(not any(outcomes["covers" if contract == "through" else "exact"].values()))


def validate(obj):
    need(data.prior.digest(PLAN) == obj["plan"] == PLAN_PIN)
    need(obj["reference"] == data.REFERENCE)
    need(
        obj["credit"]["source"] == data.SOURCE
        and obj["credit"]["license"] == data.LICENSE
    )
    meta = data.metadata()
    need(set(obj["periods"]) == set(meta))
    need(sum(len(d["days"]) for d in meta.values()) == 102)
    for block in obj["periods"].values():
        need(set(block) == set(VARIANTS))
        for values in block.values():
            check(values)
        need(all(block["tomorrow"][k] <= v for k, v in block["standard"].items()))
    need(obj["totals"] == data.roll(obj["periods"].values()))
    need(set(obj["methods"]) == set(VARIANTS))
    for mode, row in obj["totals"].items():
        check(row)
        need(obj["methods"][mode] == compare_rules(row))
    return obj


def read():
    need(data.prior.digest(OUT) == PIN)
    return validate(json.loads(OUT.read_bytes()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay", action="store_true", help="Recompute using 102 local retail issues"
    )
    args = parser.parse_args()
    obj = read()
    if args.replay:
        need(validate(compute()) == obj)
    stats = obj["methods"]["standard"]["through"]
    print(
        "Correction retail verified",
        obj["totals"]["standard"]["eligible"],
        stats["supported"],
        stats["revision"],
    )


if __name__ == "__main__":
    main()
