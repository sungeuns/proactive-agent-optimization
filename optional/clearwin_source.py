"""Offline support for a partial-table fallback. No coupon price is imputed."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from functools import reduce
from itertools import combinations, permutations
from operator import or_

from tools.sale_times import require

from . import relaytime_source as previous

OUT = previous.OUT.with_name("clearwin-source.json")
PIN = "6990868161142252af29218a321715635fc28e434ed634603035d8661a023e0c"
RANKS = ("reach", "expiry")
DATE_MODES = ("within", "clipped")
ELIGIBILITY = ("assigned", "spent")


def union(values):
    return reduce(or_, values, 0)


def catalogue(rows):
    """Rows are (code,first,last,audience bitset,dated redemptions)."""
    cells = defaultdict(lambda: defaultdict(list))
    for u, start, end, mask, claims in rows:
        for d in range(start, end + 1):
            cells[d][u].append((mask, claims))
    days = sorted(cells)
    spans = {}
    for day in days:
        for code in cells[day]:
            if code in cells.get(day - 1, {}):
                continue
            end = day
            while code in cells.get(end + 1, {}):
                end += 1
            for d in range(day, end + 1):
                spans[d, code] = (code, day, end)
    required = {spans[d, k] for d in days if len(cells[d]) <= 2 for k in cells[d]}
    possible = set(spans.values()) - required
    ranking = {}
    for rank in RANKS:
        leaders = {}
        for d in days:

            def key(u, d=d, rank=rank):
                end = spans[d, u][2]
                if rank == "expiry":
                    return (end, u)
                reach = union(mask for mask, _ in cells[d][u]).bit_count()
                return (-reach, -end, u)

            leaders[d] = sorted(cells[d], key=key)[:2]
        retained = {spans[d, k] for d in days for k in leaders[d]}
        omitted = set(spans.values()) - retained
        require(omitted <= possible)
        ranking[rank] = (
            len(omitted),
            leaders,
            {d: [u for u in cells[d] if spans[d, u] in retained] for d in days},
        )
    return cells, spans, len(possible), ranking


def available(cell, today, spent):
    """For a future campaign use only records strictly earlier than today's query."""
    masks = {}
    for name, entries in cell.items():
        result = 0
        for members, claims in entries:
            if spent:
                members &= ~union(bit for when, bit in claims if when < today)
            result |= members
        masks[name] = result
    return masks


def two_missing(masks, active):
    return union(active & ~(a | b) for a, b in combinations(masks.values(), 2))


def ranked_missing(masks, names, active):
    return active & ~(masks[names[0]] | masks[names[1]]) if len(names) == 2 else 0


def partitions(spans):
    """All static orders and two-way splits per independent time component.

    Cross-component relative ranks never co-occur. Any omitted row in
    another component makes the entire product table potentially partial.
    """
    parts = []
    for row in sorted(set(spans.values()), key=lambda r: r[1]):
        if not parts or row[1] > max(x[2] for x in parts[-1]):
            parts.append([])
        parts[-1].append(row)
    maxima = []
    trials = []
    for part in parts:
        require(len(part) <= 6)
        profiles = {
            frozenset(row for row in part if row[1] <= day <= row[2])
            for e in part
            for day in (e[1], e[2] + 1)
        } - {frozenset()}
        combinations_by_profile = defaultdict(set)
        most = 0
        for order in permutations(part):
            for split in range(len(part) + 1):
                bands = (order[:split], order[split:])
                initial = {
                    a: tuple(tuple(row for row in band if row in a) for band in bands)
                    for a in profiles
                }
                keep = {
                    r for pair in initial.values() for band in pair for r in band[:2]
                }
                lost = len(part) - len(keep)
                most = max(most, lost)
                for a, (first, second) in initial.items():
                    if len(first) >= 2:
                        leading = tuple(r[0] for r in first[:2])
                        other = tuple(r[0] for r in second if r in keep)
                        hidden = tuple(r[0] for r in first if r not in keep)
                        combinations_by_profile[a].add((leading, other, hidden, lost))
        maxima.append(most)
        trials.append(combinations_by_profile)
    possible = {}
    for i, part in enumerate(trials):
        for active, options in part.items():
            possible[active] = {
                (pair, other, hidden)
                for pair, other, hidden, lost in options
                if lost or sum(maxima) > maxima[i]
            }
    return possible, sum(maxima)


def static_check(cells, spans, spent):
    options, maximum = partitions(spans)
    counts = Counter()
    for d, cell in cells.items():
        masks = available(cell, d, spent)
        active = union(masks.values())
        if len(cell) < 3 or not two_missing(masks, active):
            continue
        blocked = alternative = hidden_available = simultaneous = 0
        for pair, other, hidden in options[frozenset(spans[d, u] for u in cell)]:
            hit = ranked_missing(masks, pair, active)
            blocked |= hit
            visible = union(masks[u] for u in other)
            invisible = union(masks[u] for u in hidden)
            alternative |= hit & visible
            hidden_available |= hit & invisible
            simultaneous |= hit & visible & invisible
        counts["any_static"] += blocked.bit_count()
        counts["other_group"] += alternative.bit_count()
        counts["hidden_available"] += hidden_available.bit_count()
        counts["both_available"] += simultaneous.bit_count()
    counts["max_omitted_here"] = maximum
    counts["rows_here"] = len(set(spans.values()))
    return counts


def observe(cells, possible, ranking, spent):
    totals = Counter()
    distinct = 0
    future_people = 0
    for d, cell in cells.items():
        masks = available(cell, d, spent)
        active = union(masks.values())
        if not active:
            continue
        n = active.bit_count()
        totals["available"] += n
        if len(masks) >= 2:
            totals["overlap"] += n
        if len(masks) < 3 and not possible:
            continue
        blocked = two_missing(masks, active)
        hits = blocked.bit_count()
        if len(masks) >= 3:
            gaps = [
                (active & ~(a | b)).bit_count()
                for a, b in combinations(masks.values(), 2)
            ]
            totals["triple"] += n
            totals["any_pair"] += hits
            totals["pair_best"] += min(gaps)
            totals["pair_worst"] += max(gaps)
            totals["blocked_product_days"] += bool(hits)
            if len(masks) >= 4:
                totals["four_plus"] += n
                totals["any_pair_four"] += hits
        if not possible:
            continue
        totals["in_catalogue"] += n
        totals["today"] += hits
        distinct |= blocked
        future = 0
        same_codes = 0
        future_rank = Counter()
        for step in range(1, 7):
            later = cells.get(d + step, {})
            if len(later) < 2:
                continue
            later_masks = available(later, d, spent)
            future |= two_missing(later_masks, active)
            same_codes |= two_missing(
                {u: m for u, m in later_masks.items() if u in cell}, active
            )
            for name, (omitted, leaders, retained) in ranking.items():
                if omitted:
                    future_rank[name] |= ranked_missing(
                        later_masks, leaders[d + step], active
                    )
        only = future & ~blocked
        future_people |= only
        totals["later_only"] += only.bit_count()
        totals["later_same_codes"] += (only & same_codes).bit_count()
        for name, (omitted, leaders, retained) in ranking.items():
            if omitted:
                current = ranked_missing(masks, leaders[d], active)
                totals[name + "_today"] += current.bit_count()
                totals[name + "_later_only"] += (
                    future_rank[name] & ~current
                ).bit_count()
                totals[name + "_retained_alternative"] += (
                    current & union(masks[k] for k in retained[d])
                ).bit_count()
    return totals, distinct, future_people


def measure(data, scope):
    require(scope in DATE_MODES)
    windows = {}
    for c, kind, a, b in data["campaign_descriptions"]:
        if kind not in ("Type B", "Type C"):
            continue
        if scope == "within" and (a < previous.FIRST or b > previous.LAST):
            continue
        start, end = max(previous.FIRST, a), min(previous.LAST, b)
        if start <= end:
            windows[c] = start, end
    people = {
        h: 1 << i
        for i, h in enumerate(sorted({h for c, h in data["campaigns"] if c in windows}))
    }
    members = defaultdict(int)
    for c, h in data["campaigns"]:
        if c in windows:
            members[c] |= people[h]
    claims = defaultdict(list)
    for h, u, c, d in data["coupon_redemptions"]:
        if c in windows and windows[c][0] <= d <= windows[c][1]:
            require(bool(members[c] & people[h]))
            claims[c, u].append((d, people[h]))
    products = defaultdict(set)
    for u, p, c in data["coupons"]:
        if c in windows:
            products[p].add((c, u))
    structure = Counter(
        campaigns=len(windows), products=len(products), households=len(people)
    )
    stats = {name: Counter() for name in ELIGIBILITY}
    current = Counter()
    later = Counter()
    for links, weight in Counter(frozenset(x) for x in products.values()).items():
        cells, spans, possible, ranking = catalogue(
            [(u, *windows[c], members[c], claims[c, u]) for c, u in links]
        )
        structure["rows"] += len(set(spans.values())) * weight
        structure["possible_rows"] += possible * weight
        structure["possible_products"] += bool(possible) * weight
        for name, (omitted, _, _) in ranking.items():
            structure[name + "_omitted"] += omitted * weight
            structure[name + "_products"] += bool(omitted) * weight
        profile = Counter(map(len, cells.values()))
        for k, n in profile.items():
            structure["active_" + str(k)] += n * weight
        for label in ELIGIBILITY:
            part, now, after = observe(cells, possible, ranking, label == "spent")
            if now:
                part.update(static_check(cells, spans, label == "spent"))
            for key, value in part.items():
                stats[label][key] += value * weight
            stats[label]["products_today"] += bool(now) * weight
            stats[label]["products_later_only"] += bool(after) * weight
            current[label] |= now
            later[label] |= after
    for label, part in stats.items():
        part["households_today"] = current[label].bit_count()
        part["households_later_only"] = later[label].bit_count()
        for name in RANKS:
            for key in ("today", "later_only", "retained_alternative"):
                part[name + "_" + key] += 0
        part["any_pair_four"] += 0
        part["four_plus"] += 0
    return {"counts": dict(structure), **{k: dict(v) for k, v in stats.items()}}


def wire_limit():
    """Upper length only. Placeholders are never processed as prices or bytes sent."""

    def size(v):
        return len(json.dumps(v, separators=(",", ":")).encode())

    full = size({"version": 1, "info": {}, "offers": []})
    small = size(
        {"version": 1, "info": {}, "count": 5, "source": "x" * 64, "bands": []}
    )
    one_row = size([1000000000, 1000000000, "r1", "x" * 18]) + 1
    return {
        "overhead": small - full,
        "one_row_max": one_row,
        "excess_min": small - full - one_row,
    }


def build():
    data = previous.load()
    return {
        "pins": previous.PINS,
        "prior": previous.PIN,
        "identity": wire_limit(),
        "panels": {scope: measure(data, scope) for scope in DATE_MODES},
    }


def verify(data):
    raw = previous.OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == data["prior"] == previous.PIN)
    require(data["pins"] == previous.PINS and data["identity"] == wire_limit())
    reference = previous.verify(json.loads(raw))["panels"]
    require(set(data["panels"]) == set(DATE_MODES))
    for scope, panel in data["panels"].items():
        counts = panel["counts"]
        baseline = reference["full_bc" if scope == "within" else "clip_bc"]["upc"]
        for key in ("products", "households", "campaigns"):
            require(counts[key] == baseline[key])
        require(
            sum(v for k, v in counts.items() if k.startswith("active_"))
            == baseline["total"]["product_days"]
        )
        require(
            counts["active_3"] + counts["active_4"] == baseline["overlap"]["three_plus"]
        )
        require(
            counts["possible_products"] <= counts["possible_rows"] <= counts["rows"]
        )
        for case in ELIGIBILITY:
            r = panel[case]
            if case == "assigned" or scope == "within":
                ref = (
                    baseline if case == "assigned" else reference["remove_used"]["upc"]
                )
                require(r["available"] == ref["total"]["assigned"])
                require(r["overlap"] == ref["overlap"]["assigned"])
                for key in ("pair_best", "pair_worst"):
                    require(r[key] == ref["overlap"][key])
            require(
                0
                <= r["pair_best"]
                <= r["pair_worst"]
                <= r["any_pair"]
                <= r["triple"]
                <= r["overlap"]
                <= r["available"]
            )
            require(r["any_pair_four"] <= min(r["any_pair"], r["four_plus"]))
            require(r["products_today"] <= counts["possible_products"])
            require(r["households_today"] <= counts["households"])
            require(0 <= r["any_static"] <= r["today"] <= r["any_pair"])
            require(
                0 <= r["both_available"] <= min(r["other_group"], r["hidden_available"])
            )
            require(max(r["other_group"], r["hidden_available"]) <= r["any_static"])
            require(0 <= r["later_same_codes"] <= r["later_only"])
            require(r["today"] + r["later_only"] <= r["in_catalogue"] <= r["available"])
            require(r["max_omitted_here"] <= r["rows_here"] <= counts["rows"])
            for name in RANKS:
                require(counts[name + "_omitted"] <= counts["possible_rows"])
                require(
                    0
                    <= r[name + "_retained_alternative"]
                    <= r[name + "_today"]
                    <= r["today"]
                )
                require(
                    r[name + "_today"] + r[name + "_later_only"]
                    <= r["today"] + r["later_only"]
                )
    primary = data["panels"]["within"]["assigned"]
    require(
        (primary["products_today"], primary["rows_here"], primary["max_omitted_here"])
        == (1, 5, 1)
    )
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--record", action="store_true")
    mode.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    require(__debug__, "Run without -O to check the source tables")
    if args.record:
        OUT.write_text(json.dumps(verify(build()), indent=2, sort_keys=True) + "\n")
    raw = OUT.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    print("Clearwin source", digest)
    if not args.record:
        require(digest == PIN)
    saved = verify(json.loads(raw))
    if args.replay:
        require(saved == verify(build()))


if __name__ == "__main__":
    main()
