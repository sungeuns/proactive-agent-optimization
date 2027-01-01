"""Replay a fixed number of coupon choices using only prelaunch purchases."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "artifacts/coupons"
OUTPUT = ROOT / "results/coupons.json"
HASHES = {
    "campaign_descriptions.rda": "601bd17ea1a6de92cc288f393164813fbaf293b997d44054dcf1f3ebbe8dacee",
    "campaigns.rda": "33c7b3dc1bc722d465f97416fb1327c6a9a640190e464c73e354bce8c001a772",
    "coupon_redemptions.rda": "4b68148175ed19300bb2615d68d1a0300a5f971db3240819ab5d92e5919e1598",
    "coupons.rda": "4d87effce5b8813c0934b581a83292707347577743320ca746878de89cc16f34",
    "transactions.rds": "1fa0700033f1e5d9bb6b09e2be063d8d68474d346e95c50f2833e09d083e0007",
}
FIRST = date(2017, 1, 1).toordinal()
LAST = date(2017, 12, 31).toordinal()
CUT = date(2017, 7, 1).toordinal()
DELAYS = (0, 1, 7, 14, 30)
RULES = ("lottery", "popular", "representative", "frequency", "recent", "rotated")


def load(folder):
    # Optional dependencies only needed when replaying the original binary tables.
    import pyreadr

    def read(key):
        path = folder / key
        if hashlib.sha256(path.read_bytes()).hexdigest() != HASHES[key]:
            raise ValueError(f"Unexpected data snapshot for {key}")
        (frame,) = pyreadr.read_r(path).values()
        return frame

    dates = read("campaign_descriptions.rda")
    campaigns = read("campaigns.rda")
    coupons = read("coupons.rda")
    uses = read("coupon_redemptions.rda")
    lines = read("transactions.rds")
    counts = {
        "campaigns": len(dates),
        "assignments": len(campaigns),
        "mapping_rows": len(coupons),
        "redemption_rows": len(uses),
        "transaction_rows": len(lines),
    }
    # pyreadr returns naive POSIX instants in UTC by default.
    times = lines["transaction_timestamp"]
    if times.dt.tz is None:
        times = times.dt.tz_localize("UTC")
    lines["day"] = times.dt.tz_convert("America/New_York").dt.dayofyear + FIRST - 1
    counts["rows_missing_day"] = int(lines.day.isna().sum())
    active = lines[
        (lines["quantity"] > 0)
        & lines["product_id"].isin(coupons["product_id"])
        & lines.day.notna()
    ]
    history = [
        (int(day), h, p, discount > 0)
        for day, h, p, discount in active[
            ["day", "household_id", "product_id", "coupon_disc"]
        ].itertuples(index=False, name=None)
    ]
    return {
        "source_rows": counts,
        "windows": {
            row.campaign_id: (
                row.campaign_type,
                row.start_date.toordinal(),
                row.end_date.toordinal(),
            )
            for row in dates.itertuples()
        },
        "membership": [
            (row.campaign_id, row.household_id) for row in campaigns.itertuples()
        ],
        "mapping": [
            (row.campaign_id, row.coupon_upc, row.product_id)
            for row in coupons.itertuples()
        ],
        "uses": [
            (
                row.campaign_id,
                row.household_id,
                row.coupon_upc,
                row.redemption_date.toordinal(),
            )
            for row in uses.itertuples()
        ],
        "history": history,
    }


def exclusions(info):
    kind, start, end = info
    if kind not in {"Type B", "Type C"}:
        return "unknown_selection"
    if start < FIRST or end > LAST:
        return "boundary"
    if start > end:
        raise ValueError("Invalid campaign window")
    return None


def labels(windows, people, products, uses):
    """Keep first in-window redemption per offering, including launch-day ambiguity."""
    first = {}
    excluded = Counter()
    for c, h, u, d in uses:
        reason = exclusions(windows[c])
        _, start, end = windows[c]
        if reason:
            excluded[reason] += 1
        elif h not in people[c]:
            excluded["unassigned"] += 1
        elif u not in products[c]:
            excluded["unmapped"] += 1
        elif not start <= d <= end:
            excluded["outside_dates"] += 1
        else:
            key = (c, h, u)
            if key in first:
                excluded["additional_rows"] += 1
            first[key] = min(first.get(key, d), d)
    return first, excluded


def rank(c, group, maps, history, start):
    """Rank all UPCs for each participant before observing any outcome."""
    people = sorted(group)
    offers = sorted(maps)
    by_product = defaultdict(set)
    for u in offers:
        for p in maps[u]:
            by_product[p].add(u)
    reach = defaultdict(set)
    for day, h, p, _ in history:
        if FIRST <= day < start and p in by_product:
            reach[p].add((h, day))
    all_days = defaultdict(set)
    single_days = defaultdict(set)
    popularity = Counter()
    for u, items in maps.items():
        representative = min(items, key=lambda p: (-len(reach[p]), p))
        for h, d in reach[representative]:
            single_days[h, u].add(d)
        total = set()
        for p in items:
            total.update(reach[p])
        popularity[u] = len(total)
        for h, d in total:
            all_days[h, u].add(d)

    for i, h in enumerate(people):
        other = people[(i + 1) % len(people)]
        scores = {r: {} for r in RULES}
        for u in offers:
            draw = hashlib.sha256(f"offerwatch-v1|{c}|{h}|{u}".encode()).digest()
            public = (-popularity[u], draw)
            scores["lottery"][u] = (draw,)
            scores["popular"][u] = public
            scores["representative"][u] = (-len(single_days[h, u]), *public)
            scores["frequency"][u] = (-len(all_days[h, u]), *public)
            scores["recent"][u] = (-max(all_days[h, u], default=0), *public)
            scores["rotated"][u] = (-len(all_days[other, u]), *public)
        yield (
            h,
            {k: sorted(offers, key=v.__getitem__) for k, v in scores.items()},
            max(len(all_days[h, u]) for u in offers),
        )


def receipt_links(indices, c, h, u, d, products):
    lines = indices.get((h, d), ())
    candidates = [discount for p, discount in lines if p in products[c][u]]
    return len(candidates), sum(candidates)


def tally(eligible, selected, start, end, budget):
    # Only use-after-launch is a success. Additional delay also censors its own day.
    base = set(selected["frequency"][:budget]) & eligible.keys()
    counts = Counter(slots=min(budget, len(selected["frequency"])))
    for rule in RULES:
        chosen = selected[rule][:budget]
        covered = set(chosen) & eligible.keys()
        counts[rule + "_covered"] += len(covered)
        counts[rule + "_gain"] += len(covered - base)
        counts[rule + "_loss"] += len(base - covered)
        counts[rule + "_any"] += bool(covered)
        counts[rule + "_exclude_end"] += sum(eligible[u] < end for u in covered)
        for delay in DELAYS[1:]:
            counts[rule + "_after_" + str(delay)] += sum(
                eligible[u] > start + delay for u in covered
            )
    return counts


def attention(rows, codes):
    """Compare local abstention to within-campaign uniform thinning."""
    if not rows or not codes:
        raise ValueError("Expected campaign candidates")
    total_hits = sum(hit for _, _, hit, _ in rows)
    total_uses = sum(n for _, _, _, n in rows)
    result = {}
    for past in (False, True):
        for days in (0, 1, 2, 5, 10):
            key = ("past_use_" if past else "") + f"days_{days}"
            kept = [
                hit for n, prior, hit, _ in rows if n >= days and (prior or not past)
            ]
            share = len(kept) / len(rows)
            result[key] = Counter(
                slots=len(kept),
                covered=sum(kept),
                uniform_slots_expected=share * total_hits,
                uniform_both_expected=share * total_uses / codes,
            )
    return result


def analyze(*, source_rows, windows, membership, mapping, uses, history):
    people = defaultdict(set)
    products = defaultdict(lambda: defaultdict(set))
    for c, h in membership:
        people[c].add(h)
    for c, u, p in mapping:
        products[c][u].add(p)
    events, excluded = labels(windows, people, products, uses)
    indices = defaultdict(list)
    event_days = {(h, d) for (_, h, _), d in events.items()}
    for d, h, p, discount in history:
        if (h, d) in event_days:
            indices[h, d].append((p, discount))
    panels = {}
    for label, lower, upper in (("early", FIRST, CUT), ("late", CUT, LAST + 1)):
        counts = Counter()
        budgets = {"one": Counter(), "three": Counter()}
        uniform = Counter()
        households = set()
        sensitivity = defaultdict(Counter)
        for c, (kind, start, end) in sorted(windows.items()):
            if exclusions(windows[c]) or not lower <= start < upper:
                continue
            if not products[c] or not people[c]:
                raise ValueError("Missing audience or code map")
            households.update(people[c])
            counts["campaigns"] += 1
            counts[kind] += 1
            counts["assignments"] += len(people[c])
            counts["distinct_campaign_codes"] += len(products[c])
            counts["multi_product_codes"] += sum(
                len(items) > 1 for items in products[c].values()
            )
            counts["opportunities"] += len(products[c]) * len(people[c])
            local = Counter()
            prior_users = {h for _, h, _, d in uses if FIRST <= d < start}
            choices = []
            for h, selected, days in rank(c, people[c], products[c], history, start):
                has_history = days > 0
                counts["assignments_with_history"] += has_history
                eligible = {}
                for u in products[c]:
                    d = events.get((c, h, u))
                    if d is None:
                        continue
                    if d == start:
                        counts["launch_day"] += 1
                        continue
                    eligible[u] = d
                    counts["end_day"] += d == end
                    counts["later_redemptions"] += 1
                    counts["later_with_history"] += has_history
                    for delay in DELAYS[1:]:
                        counts[f"later_after_{delay}"] += d > start + delay
                    lines, discounted = receipt_links(indices, c, h, u, d, products)
                    for group, n in (
                        ("mapped", lines),
                        ("with_coupon_discount", discounted),
                    ):
                        counts[f"{group}_{min(n, 2)}"] += 1
                counts["assignments_with_use"] += bool(eligible)
                choices.append(
                    (
                        days,
                        h in prior_users,
                        selected["frequency"][0] in eligible,
                        len(eligible),
                    )
                )
                for key, budget in (("one", 1), ("three", 3)):
                    row = tally(eligible, selected, start, end, budget)
                    budgets[key].update(row)
                    if key == "one":
                        local.update(row)
                    uniform[key] += (
                        len(eligible) * min(budget, len(products[c])) / len(products[c])
                    )
            for name, score in attention(choices, len(products[c])).items():
                sensitivity[name].update(score)
            for rule in RULES:
                diff = local[rule + "_covered"] - local["frequency_covered"]
                sign = "up" if diff > 0 else "down" if diff < 0 else "same"
                counts[f"campaigns_{rule}_{sign}"] += 1
        counts["households"] = len(households)
        for k, summary in budgets.items():
            summary["uniform_expected"] = round(uniform[k], 6)
        for score in sensitivity.values():
            for k in ("uniform_slots_expected", "uniform_both_expected"):
                score[k] = round(score[k], 6)
        panels[label] = {"counts": counts, **budgets, "exploratory": sensitivity}
    return {
        "source_rows": source_rows,
        "sha256": HASHES,
        "campaign_exclusions": Counter(
            r for info in windows.values() if (r := exclusions(info))
        ),
        "redemption_exclusions": excluded,
        "panels": panels,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=FOLDER)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--save", action="store_true")
    args = parser.parse_args()
    data = json.dumps(analyze(**load(args.source)), sort_keys=True, indent=2) + "\n"
    if args.save:
        OUTPUT.write_text(data, encoding="utf8")
    elif args.check:
        if data != OUTPUT.read_text(encoding="utf8"):
            raise SystemExit("Coupon aggregates differ")
        print("Coupon replay matches.")
    else:
        print(data, end="")


if __name__ == "__main__":
    main()
