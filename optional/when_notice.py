"""Read-only analysis of dated seller notices with one or two paid lookups."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import combinations
from pathlib import Path

from tools.sale_times import require, unique

from . import launch_history as launch
from . import shift_history as shift

OUT = shift.OUT.with_name("when-notice.json")
PLAN = shift.PLAN.with_name("when-notice-plan.ko.md")
PIN = "a764c0aa8fbbe765e692290c31c202900df767a6c660c783f10b6cfbacb26315"
SLOTS = 3
POLICIES = {
    **{
        "".join(map(str, seq)): seq
        for n in (1, 2)
        for seq in combinations((1, 2, 3), n)
    },
    "day7": (7,),
    "day3_7": (3, 7),
    "notice1": (0,),
    "notice2": (0, 0),
}


@dataclass
class Page:
    day: date
    offers: dict
    branches: set
    products: dict


def page(day, offers, prices):
    products = defaultdict(dict)
    for (key, sku), (amount, source) in prices.items():
        offer = offers[key]
        if source == "item" and day < offer.end:
            products[key[:2], sku, offer.start][key] = amount
    return Page(day, offers, {key[:2] for key in offers}, dict(products))


def load(recent, autumn):
    reference = shift.verify(json.loads(shift.OUT.read_bytes()))["sellers"]
    for shop in shift.SELLERS:
        series = []
        for version in shift.VERSIONS:
            name = f"{shop}-{version}.csv"
            day, offers, audit = shift.read(recent / name)
            require(audit == reference[shop]["files"][name])
            if series and series[-1].day == day:
                series.pop()
            series.append(page(day, offers, {}))
        yield shop, series
    old = []
    for name in launch.FILES:
        snap, prices = launch.agenda.bulletin(autumn / name)
        offers = {k: v for k, v in snap.offers.items() if k not in snap.blocked}
        old.append(page(snap.day, offers, prices))
    yield "autumn", old


def campaigns(series):
    dates = [str(p.day) for p in series]
    require(dates == sorted(set(dates)))
    seen = set()
    counts = Counter(registered=0, beyond=0, exact=0)
    remaining = Counter()
    for i, p in enumerate(series):
        for k, offer in p.offers.items():
            key = k, offer.start
            if key in seen or offer.start <= p.day:
                continue
            seen.add(key)
            counts["registered"] += 1
            remaining[str(len(series) - 1 - i)] += 1
            counts["beyond"] += int(offer.start > series[-1].day)
            counts["exact"] += int(
                any(
                    offer.start <= later.day < offer.end
                    and later.offers.get(k) == offer
                    for later in series[i + 1 :]
                )
            )
    return {"dates": dates, **counts, "remaining": dict(remaining)}


def choose(policy, lead, elapsed):
    # A new release reveals only its ordinal number and how many days have elapsed.
    aims = (
        (lead,) * len(POLICIES[policy])
        if policy.startswith("notice")
        else POLICIES[policy]
    )
    return consume(aims, elapsed, policy.isdecimal())


def consume(targets, elapsed, ordinal=False):
    result = []
    for slot, offset in enumerate(elapsed, 1):
        if ordinal:
            take = slot in targets
        else:
            threshold = targets[len(result)]
            take = offset >= threshold or SLOTS - slot + 1 == len(targets) - len(result)
        if take:
            result.append(slot)
            if len(result) == len(targets):
                break
    return tuple(result)


def classify(original, item, later):
    key, amount = next(iter(original.products[item].items()))
    offer = original.offers[key]
    current = later.offers.get(key)
    rows = later.products.get(item, {})
    if current is None:
        status = "no_id" if key[:2] in later.branches else "no_branch"
    elif current.start != offer.start:
        status = "earlier" if current.start < offer.start else "later"
    elif current.end != offer.end:
        status = "new_end"
    elif current.terms != offer.terms:
        status = "new_terms"
    else:
        status = "same"
    active = offer.start <= later.day < offer.end
    broad = active and set(rows.values()) == {amount}
    strict = broad and current == offer and key in rows
    return status, int(broad), int(strict)


def reverse(first, pages):
    # A ceiling on coverage among later observed upcoming items, not the fraction
    # of all eligible watches. No purchaser/interest is present in the source.
    later = set()
    price_match = set()
    for p in pages:
        for item, prices in p.products.items():
            branch, _, start = item
            if (
                branch in first.branches
                and first.day < start <= p.day
                and len(set(prices.values())) == 1
            ):
                later.add(item)
                old = first.products.get(item, {})
                if len(old) == 1 and set(old.values()) == set(prices.values()):
                    price_match.add(item)
    known = later.intersection(first.products)
    return {"observed": len(later), "known": len(known), "same_price": len(price_match)}


def collect(series):
    seen = set()
    enrolled = Counter()
    coverage = {}
    groups = Counter()
    for i, p in enumerate(series):
        future = series[i + 1 : i + SLOTS + 1]
        if len(future) == SLOTS:
            coverage[str(p.day)] = reverse(p, future)
        for item, prices in p.products.items():
            if item in seen or item[2] <= p.day:
                continue
            seen.add(item)
            if len(prices) != 1:
                enrolled["multiple"] += 1
                continue
            if len(future) < SLOTS:
                enrolled["censored"] += 1
                continue
            enrolled["included"] += 1
            coded = tuple(classify(p, item, after) for after in future)
            groups[i, (item[2] - p.day).days, coded] += 1
    return {
        "flow": {k: enrolled[k] for k in ("included", "multiple", "censored")},
        "coverage": coverage,
        "patterns": [
            [i, lead, [list(s) for s in coded], n]
            for (i, lead, coded), n in sorted(groups.items())
        ],
    }


def score(dates, patterns):
    days = list(map(date.fromisoformat, dates))
    stats = Counter()
    moves = [Counter() for _ in range(SLOTS)]
    metrics = ("checks", "first", "any", "days", "delayed_days")
    policies = {
        k: {mode: Counter(dict.fromkeys(metrics, 0)) for mode in ("price", "strict")}
        for k in POLICIES
    }
    for i, lead, codes, n in patterns:
        require(
            type(i) is int
            and 0 <= i < len(days) - SLOTS
            and type(lead) is int
            and lead > 0
        )
        require(len(codes) == SLOTS and type(n) is int and n > 0)
        elapsed = [(d - days[i]).days for d in days[i + 1 : i + SLOTS + 1]]
        for j, (status, broad, strict) in enumerate(codes):
            require(
                status
                in (
                    "no_id",
                    "no_branch",
                    "same",
                    "new_end",
                    "new_terms",
                    "earlier",
                    "later",
                )
            )
            require(
                type(broad) is int and type(strict) is int and 0 <= strict <= broad <= 1
            )
            require(not broad or (elapsed[j] >= lead and status != "no_branch"))
            require(not strict or status == "same")
            moves[j][status] += n
        missing = [c[0] in ("no_id", "no_branch") for c in codes]
        stats["registered"] += n
        stats["beyond"] += n * int(lead > elapsed[-1])
        stats["due_day_observed"] += n * int(lead in elapsed)
        stats["gap"] += n * int(any(missing))
        stats["start_changed"] += n * int(
            any(c[0] in ("earlier", "later") for c in codes)
        )
        stats["unchanged_return"] += n * int(
            any(codes[j][2] and any(missing[:j]) for j in range(SLOTS))
        )
        stats["price_return"] += n * int(
            any(codes[j][1] and any(missing[:j]) for j in range(SLOTS))
        )
        for m, mode in enumerate(("price", "strict"), 1):
            hits = [slot for slot, c in enumerate(codes, 1) if c[m]]
            stats[mode] += n * int(bool(hits))
            for name, budget in POLICIES.items():
                selections = choose(name, lead, elapsed)
                require(len(selections) == len(budget))
                bits = policies[name][mode]
                bits["checks"] += n * len(selections)
                found = next((j for j in hits if j in selections), None)
                if found:
                    bits["first"] += n * int(found == hits[0])
                    bits["any"] += n
                    bits["days"] += n * elapsed[found - 1]
                    bits["delayed_days"] += n * (
                        elapsed[found - 1] - elapsed[hits[0] - 1]
                    )
    return {"population": dict(stats), "transitions": moves, "policies": policies}


def sensitivity(dates, patterns):
    days = list(map(date.fromisoformat, dates))
    announced = Counter()
    for i, lead, _, n in patterns:
        announced[str(days[i] + timedelta(days=lead))] += n

    def run(targets, offset=None):
        score = Counter(
            dict.fromkeys(
                ("same_choice", "first", "any", "strict_first", "strict_any"), 0
            )
        )
        for i, lead, rows, n in patterns:
            elapsed = [(d - days[i]).days for d in days[i + 1 : i + SLOTS + 1]]
            if offset is None:
                aim = targets
            else:
                shared = (date(2026, 10, 5) - days[i]).days + offset
                aim = (shared,) * len(targets)
            read = consume(aim, elapsed)
            score["same_choice"] += n * int(
                read == consume((lead,) * len(targets), elapsed)
            )
            for label, m in (("", 1), ("strict_", 2)):
                hits = [j for j, row in enumerate(rows, 1) if row[m]]
                if hits:
                    score[label + "first"] += n * int(hits[0] in read)
                    score[label + "any"] += n * int(bool(set(hits) & set(read)))
        return dict(score)

    study = {}
    for b in (1, 2):
        calendar = {pair: run(pair) for pair in combinations(range(1, 15), b)}
        best = {}
        for key in ("first", "any", "strict_first", "strict_any"):
            pair = max(calendar, key=lambda p: calendar[p][key])
            best[key] = [list(pair), calendar[pair][key]]
        study[str(b)] = {
            "size": len(calendar),
            "best": best,
            "october": {str(o): run((0,) * b, o) for o in range(-3, 4)},
        }
    return {"starts": dict(announced), "days": study}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(recent, autumn):
    groups = {}
    for name, series in load(recent, autumn):
        groups[name] = campaigns(series)
        if name == "autumn":
            products = collect(series)
    return {
        "plan": digest(PLAN),
        "campaigns": groups,
        "units": products,
        "sensitivity": sensitivity(groups["autumn"]["dates"], products["patterns"]),
        "comparison": score(groups["autumn"]["dates"], products["patterns"]),
    }


def verify(data):
    require(data["plan"] == digest(PLAN))
    campaigns = data["campaigns"]
    require(set(campaigns) == set(shift.SELLERS) | {"autumn"})
    for name, c in campaigns.items():
        require(
            c["dates"] == sorted(set(c["dates"]))
            and len(c["dates"]) == (6 if name == "autumn" else 13)
        )
        require(sum(c["remaining"].values()) == c["registered"])
        require(0 <= c["exact"] <= c["registered"] - c["beyond"])
    units = data["units"]
    dates = campaigns["autumn"]["dates"]
    require(set(units["coverage"]) == set(dates[:-SLOTS]))
    for row in units["coverage"].values():
        require(0 <= row["same_price"] <= row["known"] <= row["observed"])
    require(score(dates, units["patterns"]) == data["comparison"])
    require(sensitivity(dates, units["patterns"]) == data["sensitivity"])
    require(data["comparison"]["population"]["registered"] == units["flow"]["included"])
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    for mode in ("replay", "record"):
        modes.add_argument(
            "--" + mode, type=Path, nargs=2, metavar=("DECEMBER", "AUTUMN")
        )
    args = parser.parse_args()
    if args.record:
        OUT.write_text(
            json.dumps(verify(build(*args.record)), sort_keys=True, indent=2) + "\n"
        )
    else:
        require(digest(OUT) == PIN)
    result = verify(json.loads(OUT.read_bytes(), object_pairs_hook=unique))
    if args.replay:
        require(result == build(*args.replay))
    print("When", digest(OUT), result["comparison"]["population"])


if __name__ == "__main__":
    main()
