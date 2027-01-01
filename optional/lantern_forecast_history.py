"""Compare upcoming announcements with current offers and observed price returns."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from itertools import pairwise
from pathlib import Path

from tools.sale_times import require, unique

from . import boundary_history as clock
from . import cutoff_history as cutoff
from . import when_notice as notice

market = clock.archive
launch = notice.launch
agenda = launch.agenda
OUT = market.ROOT / "results/lantern-forecast-history.json"
PLAN = market.ROOT / "research/lantern-forecast-history-plan.ko.md"
PIN = "f93bb7482cbdbd8a41be38e7727ef942b5d469785c0cc5be080d1217b55f8b26"
PAIR = {"autumn": 0, "black_friday": 9}
RELATIONS = ("absent", "multiple", "same", "lower", "higher")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sources():
    return {
        "manifest": digest(market.MANIFEST),
        "notices": {k: agenda.promos.SHA[k] for k in launch.FILES},
        "references": {p.name: digest(p) for p in (PLAN, notice.OUT, cutoff.REPORT)},
    }


def relation(values, price):
    """Ambiguous current offers never turn into a guessed normal price."""
    found = set(values)
    if not found:
        return "absent"
    if len(found) > 1:
        return "multiple"
    value = found.pop()
    return "same" if value == price else "lower" if value < price else "higher"


def current(page):
    index = defaultdict(set)
    for (branch, sku, start), offers in page.products.items():
        if start <= page.day:
            index[branch, sku].update(offers.values())
    return index


def comparison(page, item, pid, price, original):
    offers = page.products.get(item, {})
    status = relation(offers.values(), price)
    if status != "same":
        return status
    if pid not in offers:
        return "new_id"
    return "same" if original == page.offers[pid] else "new_terms"


def promotional(pages):
    require(len(pages) == 6 and all(a.day < b.day for a, b in pairwise(pages)))
    active = list(map(current, pages))
    seen, patterns = set(), Counter()
    for i, page in enumerate(pages):
        for item, offers in page.products.items():
            place, sku, start = item
            if item in seen or start <= page.day:
                continue
            seen.add(item)
            require(len(offers) == 1 and i + 3 < len(pages))
            pid, amount = next(iter(offers.items()))
            original = page.offers[pid]
            j = next(t for t, p in enumerate(pages) if p.day >= start)
            require(i < j and pages[j].day < original.end)
            require(all(place in p.branches for p in pages[i:]))
            prior = comparison(pages[j - 1], item, pid, amount, original)
            after = comparison(pages[j], item, pid, amount, original)
            subsequent = any(
                p.day < original.end
                and relation(p.products.get(item, {}).values(), amount) == "same"
                for p in pages[j + 1 :]
            )
            patterns[
                str(page.day),
                str(start),
                str(pages[j - 1].day),
                str(pages[j].day),
                relation(active[i][place, sku], amount),
                relation(active[j - 1][place, sku], amount),
                prior,
                after,
                relation(active[j][place, sku], amount),
                int(subsequent),
            ] += 1
    return [[*key, n] for key, n in sorted(patterns.items())]


def load_notices(folder):
    pages = []
    for name in launch.FILES:
        snapshot, prices = agenda.bulletin(folder / name)
        offers = {k: v for k, v in snapshot.offers.items() if k not in snapshot.blocked}
        pages.append(notice.page(snapshot.day, offers, prices))
    return promotional(pages)


def promo_audit(rows):
    counts = defaultdict(Counter)
    valid = {"same", "new_id", "new_terms"}
    for row in rows:
        day, start, before, after, early, last, prior, post, other, later, n = row
        require(day <= before < start <= after)
        require(type(n) is int and n > 0 and type(later) is int and later in (0, 1))
        require(all(v in RELATIONS for v in (early, last, other)))
        require(all(v in (*RELATIONS, *valid) for v in (prior, post)))
        for field, value in (
            ("enrolled", day),
            ("current_at_enrollment", early),
            ("current_at_last_prior", last),
            ("last_prior", prior),
            ("first_due", post),
            ("any_active_first_due", other),
            ("first_due_vs_last_prior", prior + "/" + post),
        ):
            counts[field][value] += n
        c = counts["decisions"]
        c["included"] += n
        c["first_due_match"] += n * (post in valid)
        c["any_match"] += n * (post in valid or later)
        c["match_after_absence"] += n * (prior == "absent" and post in valid)
        c["match_eventually_after_absence"] += n * (
            prior == "absent" and (post in valid or later)
        )
        c["first_due_after_last_match"] += n * (prior in valid and post in valid)
        c["other_start_same_amount"] += n * (post == "absent" and other == "same")
        c["unsupported_early_but_confirmed"] += n * (early != "same" and post in valid)
    return dict(counts)


def path(prior, middle, later, limit):
    require(len(middle) == 5 and 0 < prior <= limit)
    gap = sum(1 << i for i, p in enumerate(middle) if p is None)
    out = sum(1 << i for i, p in enumerate(middle) if p is not None and p > limit)
    if later is None:
        return "unknown", out, gap
    if later > limit:
        return "above", out, gap
    return relation([later], prior), out, gap


def seasonal(folder):
    require(digest(market.MANIFEST) == clock.MANIFEST_HASH)
    files = market.validate_files(json.loads(market.MANIFEST.read_bytes()))
    records = Counter()
    for event, base in PAIR.items():
        ref = market.scan(folder, files[base])[0]
        before = market.scan(folder, files[base + 3])[0]
        tail = market.scan(folder, files[base + 7])[0]
        cohort = {
            k: [p, before.get(k), tail[k]]
            for k, p in ref.items()
            if market.qualifies(p, tail.get(k), min(cutoff.CUTS))
        }
        del ref, before, tail
        for index in range(base + 8, base + 14):
            prices = market.scan(folder, files[index])[0]
            for k, trace in cohort.items():
                trace.append(prices.get(k))
            del prices
        for k, (p, existing, prior, *middle, later) in cohort.items():
            for cut in cutoff.CUTS:
                limit = p * (100 - cut) // 100
                if prior <= limit:
                    coding = path(prior, middle, later, limit)
                    pre = (
                        "missing"
                        if existing is None
                        else "in"
                        if existing <= limit
                        else "out"
                    )
                    records[event, cut, market.MARKETS[k % 8], pre, *coding] += 1
        del cohort
    return [[*key, n] for key, n in sorted(records.items())]


def season_audit(rows):
    tally = defaultdict(lambda: defaultdict(lambda: defaultdict(Counter)))
    for event, cut, place, pre, change, out, gap, n in rows:
        require(event in PAIR and cut in cutoff.CUTS and place in market.MARKETS)
        require(pre in ("in", "out", "missing"))
        require(type(n) is int and n > 0)
        require(all(type(x) is int and 0 <= x < 32 for x in (out, gap)))
        require(out & gap == 0)
        viable = change in ("same", "lower", "higher")
        require(viable or change in ("unknown", "above"))
        for region in ("all", place):
            c = tally[event][str(cut)][region]
            c["tail"] += n
            c["reads_1_then_5"] += n * (1 if out & 1 else 2)
            c["reads_2_then_5"] += n * (1 if out & 2 else 2)
            c["reads_1_then_2_then_5"] += n * (1 if out & 1 else 2 if out & 2 else 3)
            c["pre_" + pre] += n
            c["next_" + change] += n
            if not viable:
                continue
            c["both"] += n
            c["reentered"] += n * bool(out)
            c["repeat_unproven"] += n * (not out)
            for group in ("all", "same" if change == "same" else "changed"):
                c[group + "_all_in"] += n * (not out and not gap)
                c[group + "_missing_no_exit"] += n * (not out and bool(gap))
                c[group + "_exit"] += n * bool(out)
                c[group + "_first"] += n * bool(out & 1)
                c[group + "_last"] += n * bool(out & 16)
                c[group + "_either"] += n * bool(out & 17)
                c[group + "_second_or_last"] += n * bool(out & 18)
                c[group + "_combined"] += n * bool(out & 19)
                c[group + "_lost"] += n * (bool(out & 17) and not out & 18)
                c[group + "_gained"] += n * (not out & 17 and bool(out & 18))
                c[group + "_adaptive"] += n * bool(out & (1 if pre == "out" else 16))
                for i in range(1, 4):
                    c[group + "_slot" + str(i + 1)] += n * bool(out & (1 << i))
    return tally


def record(folder, catalog):
    notices = load_notices(folder)
    prices = seasonal(catalog)
    return {
        "sources": sources(),
        "notices": notices,
        "prices": prices,
        "promotion_summary": promo_audit(notices),
        "market_summary": season_audit(prices),
    }


def encode(data):
    return (json.dumps(data, sort_keys=True, indent=2) + "\n").encode()


def verify(data):
    require(data["sources"] == sources())
    require(digest(notice.OUT) == notice.PIN)
    require(digest(market.MANIFEST) == clock.MANIFEST_HASH)
    promos = promo_audit(data["notices"])
    require(encode(data["promotion_summary"]) == encode(promos))
    reference = json.loads(notice.OUT.read_bytes())["comparison"]["population"]
    require(promos["decisions"]["included"] == reference["registered"])
    require(promos["enrolled"].total() == reference["registered"])
    prices = season_audit(data["prices"])
    require(encode(data["market_summary"]) == encode(prices))
    source = json.loads(cutoff.REPORT.read_bytes())["steam"]
    for event in PAIR:
        for cut in map(str, cutoff.CUTS):
            counts = prices[event][cut]["all"]
            require(counts["tail"] == source[event]["cuts"][cut]["during"]["last"])
            require(
                counts["tail"]
                == counts["both"] + counts["next_above"] + counts["next_unknown"]
            )
    return data


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", type=Path, nargs=2, metavar=("AUTUMN", "STEAM"))
    args = cli.parse_args()
    require(digest(OUT) == PIN)
    data = verify(json.loads(OUT.read_bytes(), object_pairs_hook=unique))
    if args.replay:
        require(encode(verify(record(*args.replay))) == OUT.read_bytes())
    print("Forecast", data["promotion_summary"]["decisions"])
    for event in PAIR:
        print(event, data["market_summary"][event]["20"]["all"])


if __name__ == "__main__":
    main()
