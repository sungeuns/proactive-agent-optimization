"""Independent five-slot replay of already decoded per-shop panels.

Dates use the primary exclusive-end convention. A missing branch is not a
visit. Counts concern eligibility on sampled days, never continuous coverage.
"""

from collections import Counter, defaultdict

POLICIES = ("price", "return", "id", "start", "end")
SLOTS = 5
GROUPS = ("singleExpired", "singleOpen", "lastCensored", "multiple")


def _maximum(windows):
    """Expand each date into five individual slots and find augmenting paths."""
    occupied = {}

    def assign(event, checked):
        for visit in windows[event]:
            for i in range(SLOTS):
                slot = visit, i
                if slot in checked:
                    continue
                checked.add(slot)
                if slot not in occupied or assign(occupied[slot], checked):
                    occupied[slot] = event
                    return True
        return False

    for event in windows:
        assign(event, set())
    return len(occupied)


def _truth(shop, base, summary):
    anchor = shop[0][0]
    windows = defaultdict(dict)
    history = defaultdict(set)
    last_start = {}
    reused = 0
    for visit, (day, rows) in enumerate(shop):
        if (visit and day <= shop[visit - 1][0]) or len(rows) != len(
            {r[0] for r in rows}
        ):
            raise ValueError("Out-of-order shop days or ambiguous item")
        for sku, price, promo, start, end in rows:
            if sku not in base or not start <= day < end:
                raise ValueError("Expected registered, in-window rows")
            event = sku, start
            if price <= base[sku][0] and start > anchor:
                if not windows[event]:
                    previous = history[sku, promo]
                    summary["events"] += 1
                    summary["late"] += day > start
                    summary["same"] += price == base[sku][0]
                    summary["firstIdMatchesRegistration"] += promo == base[sku][1]
                    summary["firstIdSeenEarlier"] += bool(previous)
                    summary["firstIdEarlierDifferentStart"] += bool(previous - {start})
                    # The primary comparison uses only the last observed start
                    # for this ID. The separate diagnostic retains every date.
                    reused += last_start.get((sku, promo), start) != start
                windows[event][visit] = (price, promo, end)
            history[sku, promo].add(start)
            last_start[sku, promo] = start
    return windows, reused


def _choices(shop, base, mode, scores):
    """Consume active item rows in order. No future eligibility enters ranking."""
    initial = shop[0][0]
    previous = {sku: item[0] for sku, item in base.items()}
    selected = set()
    waiting = {}
    found = set()
    for n, (day, rows) in enumerate(shop[1:], 1):
        queue = {}
        for sku, price, promo, start, end in rows:
            cap, original = base[sku]
            if price > cap:
                continue
            if mode == "price":
                if price == cap:
                    continue
                tag = price
            elif mode == "return":
                # An unchanged offer can still be waiting from an earlier day.
                if previous.get(sku) == price and sku not in waiting:
                    continue
                tag = price
            elif mode == "id":
                if promo == original:
                    continue
                tag = promo
            else:
                if start <= initial:
                    continue
                tag = start
            if mode != "return" and (sku, tag) in selected:
                continue
            since = waiting.get(sku, {}).get(tag, n)
            rank = (end if mode == "end" else "", since, sku)
            queue[sku] = rank, tag, start, price
        previous = {sku: price for sku, price, *_ in rows}
        for sku in sorted(queue, key=lambda key: queue[key][0])[:SLOTS]:
            _, tag, start, price = queue.pop(sku)
            selected.add((sku, tag))
            if start <= initial:
                scores["old"] += 1
            elif (sku, start) in found:
                scores["duplicates"] += 1
            else:
                found.add((sku, start))
                scores["hits"] += 1
                scores["same"] += price == base[sku][0]
        waiting = {sku: {tag: rank[1]} for sku, (rank, tag, _, _) in queue.items()}
    return found


def _support(shop, base, windows, hits, summary, groups, distinct):
    for event, observed in windows.items():
        sku, start = event
        first = min(observed)
        price, promo, end = observed[first]
        ids = {r[1] for r in observed.values()}
        summary["anyIdMatchesRegistration"] += base[sku][1] in ids
        summary["multipleIds"] += len(ids) > 1
        summary["single"] += len(observed) == 1
        if first + 1 == len(shop):
            label = "lastCensored"
        else:
            open_next = shop[first + 1][0] < end
            summary["nextObserved"] += 1
            summary["nextBeforeEnd"] += open_next
            summary["nextEligible"] += first + 1 in observed
            summary["nextEligibleBeforeEnd"] += open_next and first + 1 in observed
            summary["nextUnchanged"] += observed.get(first + 1) == observed[first]
            summary["gapThenReturn"] += first + 1 not in observed and len(observed) > 1
            if len(observed) > 1:
                label = "multiple"
            elif open_next:
                label = "singleOpen"
            else:
                # Relative to the initially posted end, not a verified withdrawal.
                label = "singleExpired"
                distinct["skus"].add(sku)
                distinct["promos"].add(promo)
        counts = groups[label]
        counts["events"] += 1
        counts["lower"] += price < base[sku][0]
        counts["onStartDay"] += start == shop[first][0]
        counts["gained"] += event in hits["end"] and event not in hits["start"]
        counts["lost"] += event in hits["start"] and event not in hits["end"]
        for mode in POLICIES:
            counts[mode] += event in hits[mode]


def audit(shops, expected):
    """Validate the primary JS arm and return only aggregate support diagnostics."""
    summary = Counter(
        dict.fromkeys(
            (
                "events",
                "same",
                "late",
                "firstIdMatchesRegistration",
                "firstIdSeenEarlier",
                "firstIdEarlierDifferentStart",
                "anyIdMatchesRegistration",
                "multipleIds",
                "single",
                "nextObserved",
                "nextBeforeEnd",
                "nextEligible",
                "nextEligibleBeforeEnd",
                "nextUnchanged",
                "gapThenReturn",
            ),
            0,
        )
    )
    groups = {
        label: Counter(
            dict.fromkeys(
                ("events", "lower", "onStartDay", "gained", "lost", *POLICIES), 0
            )
        )
        for label in GROUPS
    }
    distinct = {"skus": set(), "promos": set()}
    primary = Counter(
        dict.fromkeys(("registered", "win", "loss", "tie", "best", "gained", "lost"), 0)
    )
    scores = {
        mode: Counter(dict.fromkeys(("hits", "old", "duplicates", "same"), 0))
        for mode in POLICIES
    }
    for shop in shops:
        base = {sku: (price, promo) for sku, price, promo, *_ in shop[0][1]}
        windows, reused = _truth(shop, base, summary)
        primary["reused"] += reused
        hits = {mode: _choices(shop, base, mode, scores[mode]) for mode in POLICIES}
        before, after = hits["start"], hits["end"]
        primary["registered"] += len(base)
        primary["best"] += _maximum(windows)
        primary["gained"] += len(after - before)
        primary["lost"] += len(before - after)
        primary[
            "win"
            if len(after) > len(before)
            else "loss"
            if len(after) < len(before)
            else "tie"
        ] += 1
        _support(shop, base, windows, hits, summary, groups, distinct)
    primary.update({k: summary[k] for k in ("events", "late", "same")})
    if any(expected.get(key) != n for key, n in primary.items()):
        raise ValueError("Five-slot shop totals differ")
    for mode, counts in scores.items():
        if any(expected["details"][mode].get(key) != n for key, n in counts.items()):
            raise ValueError(f"Five-slot {mode} decisions differ")
    return {
        **summary,
        "groups": {k: dict(v) for k, v in groups.items()},
        "singleExpiredDistinctWithinSeries": {k: len(v) for k, v in distinct.items()},
    }
