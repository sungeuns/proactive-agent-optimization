"""Public reference-day offsets and incomplete first-drop delivery, on the #99 panel."""

import argparse
import hashlib
import json
from collections import Counter
from itertools import combinations

from tools.sale_times import require, unique

from . import mend_groups as mend

prior = mend.prior
OUT = mend.OUT.with_name("mend-anchor.json")
PRIMARY = "682c985454066828b19854794380e5cf434e3add67cf8f50478e3a28f5d3a102"
PIN = "51024a770f19e7a2a28972c9d464494724d5357fd3e958481c1286c97fca4334"
DAYS = (9, 12, 15)
OFFSETS = (-3, -1, 0, 1, 3)
FIXED = prior.bits([5, 10])
MODES = ("now", "next", "loss", "both", "guard", "guardNext", "guardLoss", "guardBoth")
FIELDS = ("first", "episode", "ever", "better", "worse")


def crossing(days, key, registered, anchor):
    """Emit once from a public reference price, including any pre-registration days."""
    ref = days[anchor].get(key)
    if ref is None:
        return 0, "missing"
    for t in range(anchor + 1, registered + 15):
        price = days[t].get(key)
        if price is not None and price < ref:
            if t <= registered:
                return 0, "past"
            return 1 << (t - registered - 1), "sent"
    return 0, "none"


def guard(arrivals):
    plan = 0
    for deadline in (5, 10):
        day = min((arrivals & -arrivals).bit_length() or deadline, deadline)
        bit = 1 << (day - 1)
        plan |= bit
        arrivals &= ~bit
    require(plan.bit_count() == 2)
    return plan


def losses(month, premise_item, reg, sent):
    s, k = premise_item
    mask = 0
    while sent:
        bit = sent & -sent
        day = reg + bit.bit_length()
        digest = hashlib.sha256(f"mend/{month}/{s}/{k}/{day}".encode("ascii")).digest()
        if int.from_bytes(digest, "big") % 5 == 0:
            mask |= bit
        sent ^= bit
    return mask


def record(row, masks, plan, reference):
    hit = 0
    for first, run, ever in masks:
        row[0] += bool(first & plan)
        hit += bool(run & plan)
        row[2] += bool(ever & plan)
    row[1] += hit
    row[3] += hit > reference
    row[4] += hit < reference


def empty():
    return {
        "missing": 0,
        "past": 0,
        "sent": 0,
        "none": 0,
        "signals": 0,
        "lost": 0,
        "last": 0,
        "lastLost": 0,
        "silent": 0,
        "scores": {mode: [0] * len(FIELDS) for mode in MODES},
    }


def mixed(groups, signals, best):
    """Expected hits in thousandths, with random assignment of extra full reads."""
    require(0 <= signals <= groups * 2)
    high = min(signals, groups)
    higher = max(signals - groups, 0)
    total = best[0] * (groups - high) + best[1] * (high - higher) + best[2] * higher
    return (total * 1000 + groups // 2) // groups


def measure(month, catalog, days, reg):
    histories = Counter()
    groups = 0
    reference = 0
    offsets = {str(d): empty() for d in OFFSETS}
    for group in prior.assign(month, catalog, days[reg]):
        groups += 1
        masks = []
        for key, _ in group:
            readings = [d.get(key) for d in days[reg + 1 : reg + 15]]
            lower = prior.base.series(days[reg][key], readings)[0]
            histories[lower] += 1
            masks.append((lower & -lower, prior.base.first_run(lower), lower))
        fixed = sum(bool(run & FIXED) for _, run, _ in masks)
        reference += fixed
        for delta in OFFSETS:
            row = offsets[str(delta)]
            sent = 0
            for key, _ in group:
                bit, status = crossing(days, key, reg, reg + delta)
                row[status] += 1
                sent |= bit
            lost = losses(month, catalog[group[0][0]], reg, sent)
            row["signals"] += sent.bit_count()
            row["lost"] += lost.bit_count()
            row["last"] += sent >> 13
            row["lastLost"] += lost >> 13
            row["silent"] += not sent
            received = sent ^ lost
            arrivals = (sent, sent << 1, received, received << 1)
            for i, mode in enumerate(MODES):
                signal = arrivals[i % 4]
                plan = guard(signal) if i >= 4 else mend.respond(signal, 2)
                record(row["scores"][mode], masks, plan, fixed)
    for row in offsets.values():
        for mode, values in row["scores"].items():
            row["scores"][mode] = dict(zip(FIELDS, values, strict=True))
    best = prior.fixed(histories)
    weights = Counter()
    for lower, count in histories.items():
        weights[prior.base.first_run(lower)] += count
    counts = prior.base.coverage(weights)
    three = max(counts[prior.bits(t)] for t in combinations(prior.DATES, 3))
    limits = (best["2"]["episode"]["best"], three, best["4"]["episode"]["best"])
    for row in offsets.values():
        row["sameCostMilli"] = mixed(groups, row["signals"], limits)
    return {
        "groups": groups,
        "eligible": groups * 5 - histories[0],
        "fixed": reference,
        "best2": best["2"]["episode"]["best"],
        "best3": three,
        "best4": best["4"]["episode"]["best"],
        "offsets": offsets,
    }


def build():
    months = {}
    for month in prior.base.panel.prior.PINS:
        catalog, days, _ = prior.base.panel.load(month)
        months[month] = {str(r): measure(month, catalog, days, r) for r in DAYS}
        del catalog, days
    return verify(
        {"months": months, "total": prior.base.totals(months), "prior": mend.PIN}
    )


def verify(data):
    raw = mend.OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == mend.PIN == data["prior"])
    refs = json.loads(raw)["months"]
    require(
        set(data["months"]) == set(refs)
        and data["total"] == prior.base.totals(data["months"])
    )
    for month, block in data["months"].items():
        require(set(block) == set(map(str, DAYS)))
        for reg, cohort in block.items():
            n, count = cohort["groups"], cohort["eligible"]
            require(
                cohort["fixed"]
                <= cohort["best2"]
                <= cohort["best3"]
                <= cohort["best4"]
                <= count
                <= n * 5
            )
            require(set(cohort["offsets"]) == set(map(str, OFFSETS)))
            for delta, row in cohort["offsets"].items():
                require(
                    sum(row[k] for k in ("missing", "past", "sent", "none")) == n * 5
                )
                require(row["lost"] <= row["signals"] <= row["sent"])
                require(
                    row["sameCostMilli"]
                    == mixed(
                        n,
                        row["signals"],
                        [cohort[k] for k in ("best2", "best3", "best4")],
                    )
                )
                require(row["lastLost"] <= min(row["last"], row["lost"]))
                require(row["last"] <= n - row["silent"] <= row["signals"])
                if int(delta) >= 0:
                    require(row["past"] == 0)
                require(set(row["scores"]) == set(MODES))
                for score in row["scores"].values():
                    require(set(score) == set(FIELDS))
                    require(
                        score["first"] <= score["episode"] <= score["ever"] <= count
                    )
                    require(score["better"] + score["worse"] <= n)
            equal = cohort["offsets"]["0"]
            require(equal["missing"] == 0 and equal["sent"] == count)
            if reg == "15":
                ref = refs[month]
                require(n == ref["groups"] and count == ref["eligible"])
                base = ref["scores"]["2"]["none"]
                require(cohort["fixed"] == base["fixed"]["episode"])
                for case, mode in (("now", "anchor"), ("next", "anchorNext")):
                    require(equal["signals"] == base[mode]["separate"])
                    require(
                        all(
                            equal["scores"][case][k] == base[mode][k]
                            for k in FIELDS[:3]
                        )
                    )
    original = json.loads(json.dumps(data))
    for block in [original["total"], *original["months"].values()]:
        for cohort in block.values():
            del cohort["best3"]
            for row in cohort["offsets"].values():
                del row["sameCostMilli"]
    require(
        hashlib.sha256(
            (json.dumps(original, sort_keys=True, indent=2) + "\n").encode()
        ).hexdigest()
        == PRIMARY
    )
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--record", action="store_true")
    g.add_argument("--replay", action="store_true")
    args = p.parse_args()
    if args.record:
        OUT.write_text(json.dumps(build(), sort_keys=True, indent=2) + "\n")
    raw = OUT.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if not args.record:
        require(digest == PIN)
    result = verify(json.loads(raw, object_pairs_hook=unique))
    if args.replay:
        require(build() == result)
    print("Mend anchor", digest, result["total"]["15"]["eligible"])


if __name__ == "__main__":
    main()
