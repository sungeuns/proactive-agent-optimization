"""Offline re-entry analysis for public price pairs and grocery coupon assignments."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime
from itertools import combinations, groupby, pairwise
from pathlib import Path

from . import boundary_history as clock
from . import coupons, ledger_history, publisher, relaytime_source, store_prices
from . import resend_history as mx

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "results/measured/catch-ledger-sources.json"
PLAN = ROOT / "research/catch-ledger-sources-plan.ko.md"
PAIRS = tuple(combinations([4, 13, 22], 2))
MAX_GAP = 48 * 3600


def need(condition):
    if not condition:
        raise ValueError("Re-entry data mismatch")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sources():
    files = [PLAN, Path(__file__), store_prices.MANIFEST]
    files.extend(
        Path(m.__file__)
        for m in (
            clock,
            coupons,
            ledger_history,
            publisher,
            mx,
            relaytime_source,
            store_prices,
        )
    )
    return {str(p.relative_to(ROOT)): digest(p) for p in files}


def classify_price(quotes, lags):
    """Count only discounted starts confirmed by a prior list observation."""
    need(len(quotes) == len(lags) + 1 and all(0 < q <= r for q, r in quotes))
    need(all(s > 0 for s in lags))
    total = Counter(apps=1)
    latest = None
    last_full = None
    twenty_earlier = False
    for i, (q, r) in enumerate(quotes):
        if q == r:
            if last_full is None:
                last_full = i
            continue
        if last_full is None:
            continue
        total["starts"] += 1
        threshold = 5 * q <= 4 * r
        total["starts_20"] += threshold
        if latest is not None:
            j = last_full - 1
            prior = quotes[j]
            need(j >= latest and prior[0] < prior[1])
            same = prior[0] == q
            short = max(lags[j:i]) <= MAX_GAP
            total["later"] += 1
            total["less"] += q < prior[0]
            total["more"] += q > prior[0]
            total["same"] += same
            total["same_both"] += prior == (q, r)
            total["same_20"] += same and threshold
            total["later_20"] += threshold
            total["same_after_two_lists"] += same and i - last_full >= 2
            total["short"] += short
            total["short_same"] += short and same
            total["same_opening"] += quotes[latest][0] == q
        elif last_full > 0:
            # The first observed discount was already active at the first snapshot.
            total["first_after_left_censor"] += 1
        total["eligible_repeat"] += threshold and twenty_earlier
        twenty_earlier |= threshold
        latest = i
        last_full = None
    total["reentering_apps"] = int(total["later"] > 0)
    total["same_apps"] = int(total["same"] > 0)
    return total


def endpoints(quotes, a, b):
    need(0 <= a < b < len(quotes))
    first = quotes[a]
    last = quotes[b]
    result = Counter(apps=1)
    if first[0] >= first[1] or last[0] >= last[1]:
        return result
    result["discounted"] = 1
    if first[0] != last[0]:
        return result
    result["equal_sale"] = 1
    result["equal_both"] = int(first == last)
    middle = quotes[a + 1 : b]
    if any(q == r for q, r in middle):
        result["reset"] = 1
        result["reset_both"] = int(first == last)
        result["reset_same_list_throughout"] = int(
            first == last and all(r == first[1] for q, r in middle)
        )
    elif any(q != first[0] for q, r in middle):
        result["other_sale"] = 1
    else:
        result["unchanged_sale"] = 1
    return result


def deltas(files):
    return [
        int(
            (
                datetime.fromisoformat(b["end"].replace("Z", "+00:00"))
                - datetime.fromisoformat(a["start"].replace("Z", "+00:00"))
            ).total_seconds()
        )
        for a, b in pairwise(files)
    ]


def price_study():
    files = clock.manifest()
    gaps = deltas(files)
    panel = {}
    seen = set()
    first = set()
    rolling = {}
    jp = store_prices.INDEX["jp"]
    # The archive uses hundredths of a yen. Publisher notices use whole yen.
    assigned = {
        k: {a: (100 * q, 100 * r) for a, r, q, _ in rows}
        for k, rows in publisher.NOTICES.items()
    }
    common = set.intersection(*(set(v) for v in assigned.values()))
    width = len(store_prices.MARKETS)
    for i, f in enumerate(files):
        rows = ledger_history.prices(f)
        seen.update(rows)
        if i == 0:
            first.update(rows)
            panel = {k: [v] for k, v in rows.items()}
        else:
            panel = {k: v for k, v in panel.items() if k in rows}
            for k, v in panel.items():
                v.append(rows[k])
        for app in common:
            rolling.setdefault(app, []).append(rows.get(app * width + jp))
    counts = {cc: Counter() for cc in store_prices.MARKETS}
    pairs = {f"{a}_{b}": Counter() for a, b in PAIRS}
    for key, quotes in panel.items():
        cc = store_prices.MARKETS[key % width]
        counts[cc].update(classify_price(quotes, gaps))
        if cc == "us":
            for a, b in PAIRS:
                pairs[f"{a}_{b}"].update(endpoints(quotes, a, b))
    for j, cc in enumerate(store_prices.MARKETS):
        counts[cc]["any"] = sum(k % width == j for k in seen)
        counts[cc]["first"] = sum(k % width == j for k in first)
    notices = Counter()
    for app, quotes in rolling.items():
        for k, offer in assigned.items():
            _, _, names = publisher.WINDOWS[k]
            found = [
                idx
                for idx, f in enumerate(files)
                if any(key in f["path"] for key in names[:3])
            ]
            need(len(found) == 3 and all(quotes[i] == offer[app] for i in found))
        need(all(q is not None for q in quotes[7:19]))
        notices.update(endpoints(quotes, 7, 18))
    return {"regions": counts, "event_pairs_us": pairs, "publisher_jp": notices}


def trace(windows, used=None):
    """One key across distinct campaigns, inclusive dates, tied launch handled jointly."""
    result = Counter()
    latest = None
    prior_use = None
    used = used or {}
    for start, launches in groupby(sorted(windows), key=lambda r: r[0]):
        group = list(launches)
        ends = {end for _, end, _ in group}
        need(min(ends) >= start)
        result["rows"] += len(group)
        result["distinct_starts"] += 1
        result["distinct_windows"] += len(ends)
        result["tied_starts"] += len(group) - 1
        result["same_window_extras"] += len(group) - len(ends)
        if latest is not None:
            result["later"] += len(group)
            result["overlap"] += len(group) * (start <= latest)
            result["next_day"] += len(group) * (start == latest + 1)
            result["gap"] += len(group) * (start > latest + 1)
        new_use = prior_use
        for _, end, c in group:
            redeemed = used.get(c)
            if redeemed is not None:
                need(start <= redeemed <= end)
                result["redeemed"] += 1
                if new_use is None or redeemed < new_use:
                    new_use = redeemed
            if prior_use is not None and prior_use < start:
                result["after_use"] += 1
                result["used_again"] += redeemed is not None
        prior_use = new_use
        latest = max(ends if latest is None else ends | {latest})
    result["keys"] = 1
    return result


def coupon_study(data, full):
    windows = {}
    for c, kind, a, b in data["campaign_descriptions"]:
        if (
            kind in ("Type B", "Type C")
            and b >= coupons.FIRST
            and a <= coupons.LAST
            and (not full or coupons.FIRST <= a <= b <= coupons.LAST)
        ):
            windows[c] = (a, b, c)
    members = defaultdict(set)
    for c, h in data["campaigns"]:
        if c in windows:
            members[c].add(h)
    code = defaultdict(set)
    products = defaultdict(set)
    for z, p, c in data["coupons"]:
        if c in windows:
            code[z].add(c)
            products[z, p].add(c)
    uses = defaultdict(dict)
    unmatched = 0
    for h, z, c, when in data["coupon_redemptions"]:
        if c in windows:
            a, b, _ = windows[c]
            if h in members[c] and c in code.get(z, set()) and a <= when <= b:
                prior = uses[h, z]
                prior[c] = min(prior.get(c, when), when)
            else:
                unmatched += 1

    def count(mapping):
        rows = Counter()
        personal = Counter()
        for key, cs in mapping.items():
            rows.update(trace([windows[c] for c in cs]))
            groups = defaultdict(list)
            for c in cs:
                for h in members[c]:
                    groups[h].append(windows[c])
            for h, items in groups.items():
                personal.update(trace(items, uses.get((h, key))))
        return rows, personal

    codes, target = count(code)
    # Count repeated campaign subsets once, weighted by the number of product-code pairs.
    by_campaign = Counter(tuple(sorted(cs)) for cs in products.values())
    by_product = Counter()
    by_person = Counter()
    for cs, times in by_campaign.items():
        rows, personal = count({None: cs})
        for report, weight in ((by_product, rows), (by_person, personal)):
            report.update({key: times * v for key, v in weight.items()})
    return {
        "campaigns": len(windows),
        "assignments": sum(map(len, members.values())),
        "unmatched_uses": unmatched,
        "code": codes,
        "assigned_code": target,
        "product_code": by_product,
        "assigned_product_code": by_person,
    }


def changes():
    histories, times = mx.read_steam(ROOT / "artifacts/catch-ledger-sources-mx.zip")
    stats = Counter()
    for h in histories.values():
        if all(a > 0 for _, a, _ in h):
            stats.update(
                classify_price(
                    [(a, b) for _, a, b in h], [b[0] - a[0] for a, b in pairwise(h)]
                )
            )
    return {
        "counts": stats,
        "raw_apps": len(histories),
        "runs": len(times),
        "max_global_gap": max(b - a for a, b in pairwise(sorted(times))),
        "input": mx.STEAM,
    }


def measure():
    tables = relaytime_source.load()
    return {
        "sources": sources(),
        "price": price_study(),
        "changes_mx": changes(),
        "coupon": {
            "full": coupon_study(tables, True),
            "boundary": coupon_study(tables, False),
        },
    }


def verify(data):
    need(data["sources"] == sources())
    price = data["price"]
    need(set(price["regions"]) == set(store_prices.MARKETS))
    need(set(price["event_pairs_us"]) == {f"{a}_{b}" for a, b in PAIRS})
    need(data["changes_mx"]["input"] == mx.STEAM)
    for v in (*price["regions"].values(), data["changes_mx"]["counts"]):
        need(all(type(n) is int and n >= 0 for n in v.values()))
        need(v["same"] + v["less"] + v["more"] == v["later"] <= v["starts"])
        need(v["same_both"] <= v["same"] and v["same_after_two_lists"] <= v["same"])
        need(v["short_same"] <= min(v["short"], v["same"]))
        need(v["same_apps"] <= v["reentering_apps"] <= v["apps"])
        need(v["same_20"] <= v["later_20"] <= v["starts_20"])
    for raw in (*price["event_pairs_us"].values(), price["publisher_jp"]):
        v = Counter(raw)
        need(
            v["reset"] + v["unchanged_sale"] + v["other_sale"]
            == v["equal_sale"]
            <= v["discounted"]
            <= v["apps"]
        )
        need(
            v["reset_same_list_throughout"]
            <= v["reset_both"]
            <= min(v["equal_both"], v["reset"])
        )
    for cohort in data["coupon"].values():
        for key in ("assigned_code", "assigned_product_code", "code", "product_code"):
            v = cohort[key]
            need(
                v["later"]
                == v["overlap"] + v["gap"] + v["next_day"]
                == v["distinct_starts"] - v["keys"] + v["tied_starts"]
            )
            need(
                v["distinct_windows"] + v["same_window_extras"]
                == v["rows"]
                == v["distinct_starts"] + v["tied_starts"]
            )
        c = cohort["assigned_code"]
        need(c["used_again"] <= c["after_use"] <= c["later"])
    need(
        price["regions"]["us"]["same"] == 11958
        and price["regions"]["us"]["later"] == 16964
    )
    need(data["coupon"]["full"]["assigned_code"]["later"] == 889)


def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--write", action="store_true")
    group.add_argument("--replay", action="store_true")
    options = parser.parse_args()
    if options.write or options.replay:
        measured = measure()
        verify(measured)
        if options.write:
            with FILE.open("x") as f:
                json.dump(measured, f, sort_keys=True, indent=2)
                f.write("\n")
        need(json.loads(FILE.read_bytes()) == measured)
    verify(json.loads(FILE.read_bytes()))
    print("Observed re-entries, two pricing archives and grocery assignments checked")


if __name__ == "__main__":
    main()
