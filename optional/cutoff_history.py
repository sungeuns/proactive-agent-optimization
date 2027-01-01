"""Delayed offers on frozen store calendars and retailer bulletins. No I/O online."""

import argparse
import csv
import json
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from . import boundary_history as clock
from . import change_history as promo
from . import store_prices as steam
from .return_history import prices

REPORT = steam.ROOT / "results/cutoff-history.json"
CUTS = (10, 20, 50)
PRE = ("prior", "new", "uncertain")
STATES = ("same", "lower", "higher_within", "above", "unknown")
STATUS = ("extended", "closed", "replaced_start", "different_terms", "missing")
UNIT = ("1", "3", "1.0000", "NO_BODY", "0")


def require(condition):
    if not condition:
        raise ValueError("Inconsistent cutoff history")


def empty(labels):
    return Counter(dict.fromkeys(labels, 0))


def price_state(cached, current, limit):
    """Limit is an integer in the local currency's smallest recorded unit."""
    if current is None:
        return "unknown"
    if current > limit:
        return "above"
    if current == cached:
        return "same"
    return "lower" if current < cached else "higher_within"


def late_controls(tail):
    """Price-only opportunities after closure, assuming separate permission."""
    groups = ("prior", "new", "uncertain")
    result = {}
    valid = sum(sum(tail[g][s] for s in STATES[:3]) for g in groups)
    for arm in ("drop", "repeat", "recheck", "prior", "new"):
        selected = groups if arm not in groups else (arm,)
        cells = Counter({s: sum(tail[g][s] for g in selected) for s in STATES})
        read = arm not in ("drop", "repeat")
        # Repeating an old price gets credit only if still exact. This does
        # not authorize any claim that the old promotion is still running.
        exact = sum(cells[s] for s in STATES[:3]) if read else 0
        if arm == "repeat":
            exact = cells["same"]
        result[arm] = {
            "checks": cells.total() if read else 0,
            "exact_current": exact,
            "missed_current": valid - exact,
            "wrong_amount": cells.total() - cells["same"] - cells["unknown"]
            if arm == "repeat"
            else 0,
            "untested": cells["unknown"] if arm == "repeat" else 0,
        }
    return result


def market(scans, cut, *, ended):
    """Snapshot zero fixes the cap. The prior flag uses only the last pre-event scan."""
    require(len(scans) == 9 and 0 < cut < 100)
    during = scans[4 : 8 if ended else 9]
    paths = empty(
        ("registered", "seen", "exited", "returned", "same_return", "gap", "last")
    )
    tail = {k: empty(STATES) for k in PRE} if ended else None
    for k, reference in scans[0].items():
        paths["registered"] += 1
        limit = reference * (100 - cut) // 100
        first = None
        exited = gap = False
        for scan in during:
            value = scan.get(k)
            if value is None:
                gap |= first is not None
            elif value <= limit:
                if first is None:
                    first = value
            elif first is not None:
                exited = True
        if first is None:
            continue
        paths["seen"] += 1
        paths["exited"] += int(exited)
        paths["gap"] += int(gap)
        cached = during[-1].get(k)
        if cached is None or cached > limit:
            continue
        paths["last"] += 1
        paths["returned"] += int(exited)
        paths["same_return"] += int(exited and first == cached)
        if ended:
            prior = scans[3].get(k)
            group = (
                "uncertain" if prior is None else "prior" if prior <= limit else "new"
            )
            tail[group][price_state(cached, scans[8].get(k), limit)] += 1
    return {
        "during": paths,
        "post": tail,
        "price_only": late_controls(tail) if ended else None,
    }


def market_clock(name, files):
    times, (_, end), phases = clock.windows(name, files)
    ended = phases[-1] == "after"
    last = 7 if ended else 8
    if ended:
        require(times[7][1] < end <= times[8][0])
    return {
        "end_offset_last_s": [t - end for t in times[last]],
        "end_offset_next_s": [t - end for t in times[8]] if ended else None,
    }


def markets():
    files = clock.manifest()
    result = {}
    for i, name in enumerate(steam.EVENTS):
        subset = files[9 * i : 9 * (i + 1)]
        timing = market_clock(name, subset)
        ended = timing["end_offset_next_s"] is not None
        scans = [steam.scan(steam.ROOT / "artifacts/steam", row)[0] for row in subset]
        result[name] = {
            **timing,
            "cuts": {str(c): market(scans, c, ended=ended) for c in CUTS},
        }
        del scans
    return result


def unit_rows(row):
    """Restrict the same-price diagnostic to fixed single-unit item entries."""
    if not (
        row["clubid"] == "0"
        and row["additionaliscoupon"] == "0"
        and row["additionalrestrictions"] == "''"
        and row["isgiftitem"] == "1.0000"
    ):
        return ()
    return tuple(
        (key[0], amount)
        for key, amount in prices(row["groups"]).items()
        if key[1:] == UNIT
    )


def read_offers(folder):
    # The original loader pins all 12 hashes, checks the file date and identity,
    # confirms exact repeats between archives and constructs full terms digests.
    days, _ = promo.load_snapshots(folder)
    info = json.loads(promo.OUT.read_bytes())
    require({str(d): len(rows) for d, rows in days.items()} == info["rows_by_day"])
    items = {}
    for v in promo.SHA:
        with (folder / f"{v}.csv").open(encoding="utf8", newline="") as source:
            for row in promo.restore(csv.DictReader(source)):
                d = date.fromisoformat(row["promotionupdatetime"][:10])
                key = row["storeid"], row["promotionid"]
                digest = days[d][key].terms
                if digest not in items:
                    items[digest] = unit_rows(row)
    return days, items


def active(offer, day, inclusive):
    return offer.start <= day and (day < offer.end or inclusive and day == offer.end)


def status(old, latest, day, inclusive):
    if latest is None:
        return "missing"
    if old.start != latest.start:
        return "replaced_start"
    if old.terms != latest.terms:
        return "different_terms"
    return "extended" if active(latest, day, inclusive) else "closed"


def item_index(days, items, inclusive):
    index = {}
    for day, offers in days.items():
        lookup = defaultdict(set)
        for (store, number), current in offers.items():
            if active(current, day, inclusive):
                for item in items[current.terms]:
                    lookup[store, item].add((number, current.start))
        index[day] = lookup
    return index


def single_index(days, items, inclusive):
    """One comparison only if a store has one matching unit row for this code."""
    singles = {}
    for d, offers in days.items():
        posting = {}
        for (branch, number), offer in offers.items():
            if active(offer, d, inclusive):
                for code, amount in items[offer.terms]:
                    key = branch, code
                    posting[key] = None if key in posting else (number, offer, amount)
        singles[d] = posting
    return singles


PAIRS = ("multiple", "extension", "terms_changed", "restart", "new", "overlap")


def paired_state(old, key, item, singles, day, after, inclusive):
    """Post-hoc check on same-amount pairs only, requiring unique unit offers."""
    branch, number = key
    code, amount = item
    first = singles[day].get((branch, code))
    second = singles[after].get((branch, code))
    if first is None or second is None:
        return "multiple"
    new_number, latest, current = second
    require(first == (number, old, amount) and current == amount)
    if new_number == number and latest.start == old.start:
        return "extension" if latest.terms == old.terms else "terms_changed"
    if active(old, latest.start, inclusive) or latest.start < old.start:
        return "overlap"
    return "restart" if new_number == number else "new"


def item_state(old, key, item, index, day, after, outcome):
    """The same price can also be published under a new offer number."""
    branch, number = key
    now = index[after].get((branch, item), set())
    if (number, old.start) in now:
        return "exact" if outcome == "extended" else "changed_terms"
    if any(n == number for n, _ in now):
        return "other_start"
    if now:
        before = index[day].get((branch, item), set())
        return "parallel" if before & now else "other_number"
    return "not_found"


OBS = (
    "watches",
    "pre_followed",
    "shortened",
    "lengthened",
    "closed_early",
    "pre_missing",
    "pre_changed",
    "pre_replaced",
    "censored",
    "due",
    "predicted",
    "recovered",
    "known_earlier",
    "gap_before_extension",
)
ITEMS = (
    "exact",
    "changed_terms",
    "other_start",
    "parallel",
    "other_number",
    "not_found",
)


UNIT_HISTORY = (
    "initial",
    "repeated",
    "higher",
    "lower",
    "strict_extension_with_interim",
    "uninterrupted_extension",
    "new_after_all_seen_ends",
)


def unit_history(stats, item, key, old, singles, pre, day):
    """Did a later posting contradict the first price even before the old end?"""
    branch, number = key
    code, amount = item
    if not pre or singles[day].get((branch, code)) is None:
        return
    stats["initial"] += 1
    quotes = []
    for d, _, _ in pre:
        candidate = singles[d].get((branch, code))
        if candidate is None:
            continue
        n, offer, value = candidate
        if n == number and offer.start == old.start:
            quotes.append(value)
    if quotes:
        stats["repeated"] += 1
        stats["higher"] += int(max(quotes) > amount)
        stats["lower"] += int(min(quotes) < amount)


def two_visits(pairs):
    """Restrict to clean publication categories, not verified new campaigns."""
    distinct = pairs["new"] + pairs["restart"]
    return {
        arm: {
            "second": second,
            "repeat_extension": repeated,
            "skip_distinct": distinct - second + repeated,
        }
        for arm, second, repeated in (
            ("amount", 0, 0),
            ("old_end", distinct + pairs["extension"], pairs["extension"]),
            ("number", pairs["new"], 0),
            ("number_start", distinct, 0),
        )
    }


def retailer(days, items, *, inclusive):
    # The same cohort is compared in both modes. The earliest encounter must
    # strictly precede the stated end even if the end date might be inclusive.
    dates = sorted(days)
    enrolled = set()
    counts, tail = empty(OBS), empty(STATUS)
    by_item = empty(ITEMS)
    postings = item_index(days, items, inclusive)
    singles = single_index(days, items, inclusive)
    pairs = empty(PAIRS)
    stats = empty(UNIT_HISTORY)
    by_end = defaultdict(Counter)
    lead = Counter()
    offsets = Counter()
    distinct = defaultdict(set)
    for i, day in enumerate(dates):
        for key, old in days[day].items():
            identity = key, old.start
            if not active(old, day, False) or identity in enrolled:
                continue
            enrolled.add(identity)
            counts["watches"] += 1
            campaign = key[1], old.start
            distinct["watches"].add(campaign)
            pre = []
            # Keep even interrupted histories. A missing bulletin cannot by
            # itself prove cancellation. Do not silently splice a new ID in.
            for later in dates[i + 1 :]:
                if not active(old, later, inclusive):
                    break
                current = days[later].get(key)
                pre.append((later, current, promo.reason(old, current)))
            counts["pre_followed"] += int(bool(pre))
            changes = {reason for _, _, reason in pre}
            for reason, label in (
                ("shorter", "shortened"),
                ("longer", "lengthened"),
                ("missing", "pre_missing"),
                ("different_terms", "pre_changed"),
                ("different_start", "pre_replaced"),
            ):
                if reason in changes:
                    counts[label] += 1
                    distinct[label].add(campaign)
            for d, value, reason in pre:
                if reason == "shorter":
                    lead[str((value.end - d).days)] += 1
                    break
            if any(
                reason == "shorter" and not active(value, d, inclusive)
                for d, value, reason in pre
            ):
                counts["closed_early"] += 1
            for item in items[old.terms]:
                unit_history(stats, item, key, old, singles, pre, day)
            next_i = i + len(pre) + 1
            if next_i == len(dates):
                counts["censored"] += 1
                continue
            after = dates[next_i]
            counts["due"] += 1
            offsets[str((after - old.end).days)] += 1
            outcome = status(old, days[after].get(key), after, inclusive)
            tail[outcome] += 1
            by_end[str(old.end)][outcome] += 1
            distinct[outcome].add(campaign)
            # Require the last pre-end reading to be a linked extension whose
            # advertised deadline still covers the post-end inspection date.
            signals = [
                reason == "longer" and active(value, after, inclusive)
                for _, value, reason in pre
            ]
            predicted = bool(signals and signals[-1])
            counts["predicted"] += int(predicted)
            if outcome == "extended":
                counts["recovered"] += int(predicted)
                counts["known_earlier"] += int(any(signals))
                counts["gap_before_extension"] += int("missing" in changes)
            for item in items[old.terms]:
                label = item_state(old, key, item, postings, day, after, outcome)
                by_item[label] += 1
                if label != "not_found":
                    kind = paired_state(old, key, item, singles, day, after, inclusive)
                    pairs[kind] += 1
                    if kind == "extension" and pre:
                        stats["strict_extension_with_interim"] += 1
                        stats["uninterrupted_extension"] += int(
                            all(
                                value is not None
                                and value.start == old.start
                                and value.terms == old.terms
                                and active(value, d, inclusive)
                                for d, value, _ in pre
                            )
                        )
                    if kind in ("new", "restart"):
                        later_start = singles[after][key[0], item[0]][1].start
                        stats["new_after_all_seen_ends"] += int(
                            all(
                                not active(value, later_start, inclusive)
                                for _, value, _ in pre
                                if value is not None and value.start == old.start
                            )
                        )
    return {
        "history": counts,
        "first_after": tail,
        "days_after": offsets,
        "items": by_item,
        "same_amount_pairs": pairs,
        "unit_history": stats,
        "two_visits": two_visits(pairs),
        "days_to_shortened_end": lead,
        "original_end": by_end,
        "distinct_id_start": {k: len(s) for k, s in distinct.items()},
    }


def retail(folder):
    days, items = read_offers(folder)
    return {
        "days": len(days),
        "rows": sum(map(len, days.values())),
        "exclusive": retailer(days, items, inclusive=False),
        "inclusive": retailer(days, items, inclusive=True),
    }


def build(folder):
    return {
        "steam_manifest_sha256": clock.MANIFEST_HASH,
        "bareket_sha256": {str(k): v for k, v in promo.SHA.items()},
        "steam": markets(),
        "bareket": retail(folder),
    }


def counts(row, columns=None):
    if columns is not None:
        require(set(row) == set(columns))
    require(all(type(n) is int and n >= 0 for n in row.values()))


def verify(report):
    files = clock.manifest()
    require(report["steam_manifest_sha256"] == clock.MANIFEST_HASH)
    require(report["bareket_sha256"] == {str(k): v for k, v in promo.SHA.items()})
    prior = json.loads(clock.REPORT.read_bytes())["panels"]
    require(set(report["steam"]) == set(steam.EVENTS))
    for i, name in enumerate(steam.EVENTS):
        timing = market_clock(name, files[9 * i : 9 * i + 9])
        panel = report["steam"][name]
        require(all(panel[k] == v for k, v in timing.items()))
        require(set(panel["cuts"]) == set(map(str, CUTS)))
        for cut, result in panel["cuts"].items():
            d = result["during"]
            counts(d)
            require(d["registered"] == sum(prior[name]["registrations"]))
            p = prior[name]["cuts"][cut]["phases"]
            require(
                p["first"] + p["later"]
                <= d["seen"]
                <= p["first"] + p["later"] + p["early"]
            )
            require(d["same_return"] <= d["returned"] <= d["exited"] <= d["seen"])
            require(d["returned"] <= d["last"] <= d["seen"] <= d["registered"])
            require(
                0
                <= d["seen"] - d["last"] - d["exited"] + d["returned"]
                <= d["gap"]
                <= d["seen"]
            )
            tail = result["post"]
            if timing["end_offset_next_s"] is not None:
                require(set(tail) == set(PRE))
                for row in tail.values():
                    counts(row, STATES)
                require(sum(sum(row.values()) for row in tail.values()) == d["last"])
                require(result["price_only"] == late_controls(tail))
            else:
                require(tail is None and result["price_only"] is None)
    bareket = report["bareket"]
    rows = json.loads(promo.OUT.read_bytes())["rows_by_day"]
    require(bareket["days"] == len(rows) and bareket["rows"] == sum(rows.values()))
    for mode in ("inclusive", "exclusive"):
        tab = bareket[mode]
        h, post, pairs = tab["history"], tab["first_after"], tab["same_amount_pairs"]
        items, units = tab["items"], tab["unit_history"]
        counts(h, OBS)
        counts(post, STATUS)
        counts(pairs, PAIRS)
        counts(items, ITEMS)
        counts(units, UNIT_HISTORY)
        counts(tab["distinct_id_start"])
        counts(tab["days_after"])
        counts(tab["days_to_shortened_end"])
        require(h["watches"] == h["censored"] + h["due"] <= bareket["rows"])
        require(h["pre_followed"] <= h["watches"])
        require(h["closed_early"] <= h["shortened"] <= h["pre_followed"])
        require(h["recovered"] <= h["predicted"] <= h["due"])
        require(h["recovered"] <= h["known_earlier"] <= post["extended"])
        require(h["gap_before_extension"] <= post["extended"])
        require(sum(tab["days_to_shortened_end"].values()) == h["shortened"])
        require(h["due"] == sum(post.values()) == sum(tab["days_after"].values()))
        require(all(int(d) >= int(mode == "inclusive") for d in tab["days_after"]))
        totals = Counter()
        for row in tab["original_end"].values():
            counts(row)
            totals.update(row)
        require(totals == Counter(post))
        require(sum(items.values()) - items["not_found"] == sum(pairs.values()))
        require(
            pairs["extension"]
            <= items["exact"]
            <= pairs["extension"] + pairs["multiple"]
        )
        require(pairs["terms_changed"] <= items["changed_terms"])
        require(pairs["restart"] <= items["other_start"])
        require(pairs["new"] <= items["other_number"])
        require(
            units["uninterrupted_extension"]
            <= units["strict_extension_with_interim"]
            <= pairs["extension"]
        )
        require(units["new_after_all_seen_ends"] <= pairs["new"] + pairs["restart"])
        require(
            max(units["higher"], units["lower"])
            <= units["repeated"]
            <= units["initial"]
        )
        require(tab["two_visits"] == two_visits(pairs))
    require(
        bareket["exclusive"]["history"]["watches"]
        == bareket["inclusive"]["history"]["watches"]
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--bareket", type=Path, help="Local folder of pinned PromoFull inputs"
    )
    parser.add_argument(
        "--write", action="store_true", help="Save after raw input verification"
    )
    args = parser.parse_args()
    if args.write and not args.bareket:
        parser.error("--write requires --bareket")
    report = build(args.bareket) if args.bareket else json.loads(REPORT.read_bytes())
    verify(report)
    if args.write:
        REPORT.write_text(json.dumps(report, sort_keys=True, indent=2) + "\n")
    elif args.bareket:
        require(json.loads(REPORT.read_bytes()) == report)
    for name, panel in report["steam"].items():
        late = panel["cuts"]["20"]["price_only"]
        print(name, late and late["recheck"])
    print("bareket", report["bareket"]["exclusive"]["same_amount_pairs"])


if __name__ == "__main__":
    main()
