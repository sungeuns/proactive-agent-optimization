"""Bound how many pending prices survive a store revision at reconnect."""

import argparse
import csv
import hashlib
import json
from collections import defaultdict
from decimal import Decimal

from tools.sale_times import require, unique

from . import boundary_history as clock
from . import store_prices as steam

ROOT = steam.ROOT
PLAN = ROOT / "research/still-history-plan.ko.md"
PLAN_SHA = "e677879cbe22715b076c59db41ef82711e93d195e4a1519471396d7c6d6a19c7"
OUT = ROOT / "results/still-history.json"
GROCERY = ROOT / "artifacts/prices-grocery"
LOOKUP = "d6aec637e83edad3c839a370e6868540d55c260a9c33606445563aa2bde40d33"
MONTHS = {
    "2025-01": "beaf17901b2d6ce371d242701e780606bdae1700aeb9e96a859b02d599deb348",
    "2025-07": "703c963b67a395aabf6949341d885513dc5491da292a6dc347aa26e6289b7a07",
    "2025-10": "261981d625594d4543b03d2c66ce7c58b914a33ef4def67e09aaad45099d9c05",
    "2026-06": "d4a527e4016a96f6bd14beaf63295fecca564aad8b836a42f15236fabee2511c",
    "2026-07": "2904d24f5b113751cf2dc58995e52779f137f4d9f4a65639acd1ec98ddfc15f5",
    "2026-08": "98b66ef52a0d7833270e4ae4a83a8b61bf0a011fc940226c27cb6bc3733860d2",
    "2026-10": "a2b9e0ef33f9e70f4d237dbab04839cadb6addc0398d8cc20e2882e599c830e6",
    "2026-11": "254a8d5f5ffba19cfe6dd5547eb0410e725f253fc22e1b8951cf73265617f1f8",
}
HOLDOUT = ("2026-10", "2026-11")
DAYS = (1, 3, 7)
SCANS = (1, 2, 3)
STATES = (
    "stable",
    "price_aba",
    "missing_return",
    "absent",
    "repriced_eligible",
    "above",
)
METHODS = ("store", "chunk100", "chunk10", "chunk2", "item")
COSTS = ("scopes", "touched", "writes")


def verify(path, expected):
    with path.open("rb") as f:
        require(
            hashlib.file_digest(f, "sha256").hexdigest() == expected, "Input changed"
        )


def categories():
    path = GROCERY / "lookup_item.csv"
    verify(path, LOOKUP)
    result = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f, strict=True):
            key = int(row["item_code"])
            require(key not in result)
            result[key] = row["item_group"], row["item_category"]
    return result


def run_start(days):
    return next(day for day in sorted(days) if set(range(day, day + 15)) <= days)


def grocery(month):
    """Freeze the local assortment on day three, independent of future presence."""
    path = GROCERY / f"pricecatcher_{month}.csv"
    verify(path, MONTHS[month])
    with path.open("rb") as f:
        next(f)
        start = run_start({int(row[8:10]) for row in f})
    paths = defaultdict(dict)
    previous = [set(), set()]
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = csv.reader(f, strict=True)
        require(next(rows) == ["date", "premise_code", "item_code", "price"])
        last = -1
        for date, store, item, price in rows:
            day = int(date[8:]) - start
            if not 0 <= day < 15:
                continue
            require(date[:7] == month and day >= last)
            last = day
            key = int(store), int(item)
            if day < 2:
                require(key not in previous[day] and Decimal(price) > 0)
                previous[day].add(key)
                continue
            shop, sku = key
            if day == 2:
                require(sku not in paths[shop])
                paths[shop][sku] = [None] * 13
            if shop in paths and sku in paths[shop]:
                path_values = paths[shop][sku]
                cents = Decimal(price) * 100
                require(path_values[day - 2] is None and cents == int(cents) > 0)
                path_values[day - 2] = int(cents)
    return start, paths, previous[0] & previous[1]


def market(files):
    """Retain one nine-observation path per app and market with an initial quote."""
    paths = defaultdict(dict)
    for j, file in enumerate(files):
        prices, _ = steam.scan(ROOT / "artifacts/steam", file)
        for key, value in prices.items():
            sku, region = divmod(key, 8)
            if not j:
                paths[region][sku] = [None] * 9
            if sku in paths[region]:
                paths[region][sku][j] = value
    return paths


def transition_mask(path):
    """Bit t is one on ANY state transition into edition t, including absence."""
    return sum(1 << t for t in range(1, len(path)) if path[t] != path[t - 1])


def status(path, q, end, cap):
    value = path[end]
    if value is None:
        return "absent"
    if value != path[q]:
        return "repriced_eligible" if value <= cap else "above"
    inside = path[q + 1 : end]
    if None in inside:
        return "missing_return"
    return "price_aba" if any(p != value for p in inside) else "stable"


def panel(gaps, with_categories):
    names = (*METHODS, "category") if with_categories else METHODS
    return {
        "catalogs": 0,
        "unknown_category_items": 0,
        "pending": 0,
        "registered_at": [0] * 5,
        "cost": {m: dict.fromkeys(COSTS, 0) for m in names},
        "gaps": {
            str(d): {
                "state": dict.fromkeys(STATES, 0),
                "eligible_on_return": 0,
                "kept": dict.fromkeys(names, 0),
                "stable_by_registration": [0] * 5,
                "stable_without_other_visible_price_edits": 0,
            }
            for d in gaps
        },
    }


def add_shop(result, paths, category=None):
    """A scope changes once per edition even if many of its members changed."""
    if not paths:
        return
    result["catalogs"] += 1
    changes = {m: defaultdict(int) for m in result["cost"]}
    pending = []
    price_changes = 0
    for i, (sku, path) in enumerate(sorted(paths.items())):
        keys = {
            "store": 0,
            "chunk100": i // 100,
            "chunk10": i // 10,
            "chunk2": i // 2,
            "item": sku,
        }
        if category is not None:
            if sku not in category:
                result["unknown_category_items"] += 1
            keys["category"] = category.get(sku)
        edits = transition_mask(path)
        for name, key in keys.items():
            changes[name][key] |= edits
        # Sensitivity only. Ignore other items' missing-data transitions.
        price_changes |= sum(
            1 << t
            for t in range(1, len(path))
            if path[t] and path[t - 1] and path[t] != path[t - 1]
        )
        cap = path[0] - 1 if category is not None else path[0] * 4 // 5
        for q in range(1, 6):
            if path[q] is not None and path[q] <= cap:
                result["registered_at"][q - 1] += 1
                pending.append((q, cap, path, keys))
                break
    result["pending"] += len(pending)
    for name, counter in changes.items():
        c = result["cost"][name]
        c["scopes"] += len(counter)
        c["touched"] += sum(bool(v) for v in counter.values())
        c["writes"] += sum(v.bit_count() for v in counter.values())
    for q, cap, path, keys in pending:
        masks = {name: changes[name][k] for name, k in keys.items()}
        for d, gap in result["gaps"].items():
            end = q + int(d)
            # A changed bit at q is part of the initial observation.
            between = (1 << (end + 1)) - (1 << (q + 1))
            state = status(path, q, end, cap)
            gap["state"][state] += 1
            gap["eligible_on_return"] += path[end] is not None and path[end] <= cap
            gap["stable_by_registration"][q - 1] += state == "stable"
            for m, mask in masks.items():
                gap["kept"][m] += not (mask & between)
            if state == "stable" and not (price_changes & between):
                gap["stable_without_other_visible_price_edits"] += 1


def merged(panels):
    first = panels[0]
    if isinstance(first, dict):
        return {k: merged([p[k] for p in panels]) for k in first}
    if isinstance(first, list):
        return [sum(values) for values in zip(*panels, strict=True)]
    return sum(panels)


def groups(months, sensitivity):
    return {
        "development": merged(
            [v[sensitivity] for m, v in months.items() if m not in HOLDOUT]
        ),
        "holdout": merged([months[m][sensitivity] for m in HOLDOUT]),
    }


def capped_24h(summary, files):
    """Diagnostic only. Treat each scan interval as the possible observation time."""
    starts = [clock.seconds(row["start"]) for row in files]
    ends = [clock.seconds(row["end"]) for row in files]
    out = {}
    for gap in SCANS:
        stable = summary["gaps"][str(gap)]["stable_by_registration"]
        out[str(gap)] = {
            "certain": sum(
                n for q, n in enumerate(stable, 1) if ends[q + gap] - starts[q] < 86400
            ),
            "possible": sum(
                n for q, n in enumerate(stable, 1) if starts[q + gap] - ends[q] < 86400
            ),
        }
    return out


def all_observed(month, record):
    """Independent direct comparisons on holdout days, including new listings."""
    days = [defaultdict(dict) for _ in range(13)]
    anchor = record["start_day"] + 2
    with (GROCERY / f"pricecatcher_{month}.csv").open(
        encoding="utf-8-sig", newline=""
    ) as f:
        for row in csv.DictReader(f):
            index = int(row["date"][-2:]) - anchor
            if 0 <= index < len(days):
                items = days[index][row["premise_code"]]
                sku = row["item_code"]
                require(sku not in items)
                items[sku] = Decimal(row["price"])
    out = {}
    for gap in DAYS:
        whole = fixed = stable = fresh = 0
        for shop, original in days[0].items():
            prices = [day.get(shop, {}) for day in days]
            for sku, reference in original.items():
                q = next(
                    (
                        t
                        for t in range(1, 6)
                        if prices[t].get(sku, reference) < reference
                    ),
                    None,
                )
                if q is None:
                    continue
                segment = prices[q + 1 : q + gap + 1]
                fresh += segment[-1].get(sku, reference) < reference
                stable += all(p.get(sku) == prices[q][sku] for p in segment)
                fixed += all(
                    p.get(k) == prices[q].get(k) for p in segment for k in original
                )
                whole += all(p == prices[q] for p in segment)
        prior = record["main"]["gaps"][str(gap)]
        require(
            (fixed, stable, fresh)
            == (
                prior["kept"]["store"],
                prior["kept"]["item"],
                prior["eligible_on_return"],
            )
        )
        out[str(gap)] = whole
    return out


def replay():
    classes = categories()
    months = {}
    for month in MONTHS:
        start, shops, earlier = grocery(month)
        main, frequent = panel(DAYS, True), panel(DAYS, True)
        for shop, paths in shops.items():
            add_shop(main, paths, classes)
            add_shop(
                frequent,
                {k: p for k, p in paths.items() if (shop, k) in earlier},
                classes,
            )
        months[month] = {"start_day": start, "main": main, "frequent": frequent}
    files = clock.manifest()
    markets = {}
    for i, name in enumerate(steam.EVENTS):
        subset = files[9 * i : 9 * (i + 1)]
        regions = market(subset)
        summary = panel(SCANS, False)
        for paths in regions.values():
            add_shop(summary, paths)
        # Elapsed intervals are between completed scans, not identified edit times.
        times = [clock.seconds(r["end"]) for r in subset]
        summary["seconds_between_files"] = {
            str(d): [times[q + d] - times[q] for q in range(1, 6)] for d in SCANS
        }
        summary["exploratory_item_below_24h"] = capped_24h(summary, subset)
        markets[name] = summary
    return {
        "plan_sha256": PLAN_SHA,
        "inputs": {
            "pricecatcher": MONTHS,
            "lookup": LOOKUP,
            "steam_manifest": clock.MANIFEST_HASH,
        },
        "months": months,
        "main": groups(months, "main"),
        "frequent": groups(months, "frequent"),
        "exploratory_store_with_arrivals": {
            m: all_observed(m, months[m]) for m in HOLDOUT
        },
        "steam": markets,
    }


def check_panel(p, gaps, with_categories):
    methods = (*METHODS, "category") if with_categories else METHODS
    limits = p["cost"]
    require(set(limits) == set(methods))
    require(set(p["gaps"]) == set(map(str, gaps)))
    require(0 <= p["unknown_category_items"] <= limits["item"]["scopes"])
    require(limits["store"]["scopes"] == p["catalogs"])
    require(len(p["registered_at"]) == 5 and sum(p["registered_at"]) == p["pending"])
    require(p["pending"] <= limits["item"]["scopes"])
    for scope in limits.values():
        require(set(scope) == set(COSTS))
        require(0 <= scope["touched"] <= scope["scopes"])
        require(
            scope["touched"] <= scope["writes"] <= (max(gaps) + 5) * scope["touched"]
        )
    for field in COSTS:
        counts = [limits[m][field] for m in METHODS]
        require(counts == sorted(counts))
        if with_categories:
            require(counts[0] <= limits["category"][field] <= counts[-1])
    last = dict.fromkeys(methods, p["pending"])
    for gap in gaps:
        row = p["gaps"][str(gap)]
        state = row["state"]
        kept = row["kept"]
        require(set(state) == set(STATES) and set(kept) == set(methods))
        require(all(type(v) is int and v >= 0 for v in state.values()))
        require(sum(state.values()) == p["pending"])
        require(kept["item"] == state["stable"])
        require(
            row["eligible_on_return"] == p["pending"] - state["absent"] - state["above"]
        )
        require(sum(row["stable_by_registration"]) == state["stable"])
        require(
            all(
                0 <= n <= total
                for n, total in zip(
                    row["stable_by_registration"], p["registered_at"], strict=True
                )
            )
        )
        require(
            kept["store"]
            <= row["stable_without_other_visible_price_edits"]
            <= kept["item"]
        )
        require(all(0 <= kept[m] <= last[m] for m in methods))
        require(
            kept["store"]
            <= kept["chunk100"]
            <= kept["chunk10"]
            <= kept["chunk2"]
            <= kept["item"]
        )
        if with_categories:
            require(kept["store"] <= kept["category"] <= kept["item"])
        if gap == 1:
            require(state["price_aba"] == state["missing_return"] == 0)
        last = kept


def check(report):
    require(
        hashlib.sha256(PLAN.read_bytes()).hexdigest()
        == PLAN_SHA
        == report["plan_sha256"]
    )
    require(
        report["inputs"]
        == {
            "pricecatcher": MONTHS,
            "lookup": LOOKUP,
            "steam_manifest": clock.MANIFEST_HASH,
        }
    )
    months = report["months"]
    require(set(months) == set(MONTHS))
    for month in HOLDOUT:
        counts = report["exploratory_store_with_arrivals"][month]
        for d in DAYS:
            require(
                0
                <= counts[str(d)]
                <= months[month]["main"]["gaps"][str(d)]["kept"]["store"]
            )
    for key in ("main", "frequent"):
        require(report[key] == groups(months, key))
        for record in months.values():
            check_panel(record[key], DAYS, True)
            require(record["frequent"]["pending"] <= record["main"]["pending"])
    require(set(report["steam"]) == set(steam.EVENTS))
    files = clock.manifest()
    for i, name in enumerate(steam.EVENTS):
        p = report["steam"][name]
        check_panel(p, SCANS, False)
        require(p["catalogs"] == len(steam.MARKETS))
        subset = files[i * 9 : i * 9 + 9]
        require(p["exploratory_item_below_24h"] == capped_24h(p, subset))
        times = [clock.seconds(r["end"]) for r in subset]
        for gap in SCANS:
            require(
                p["seconds_between_files"][str(gap)]
                == [times[q + gap] - times[q] for q in range(1, 6)]
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay", action="store_true", help="Recompute from local archives"
    )
    args = parser.parse_args()
    report = json.loads(OUT.read_text(), object_pairs_hook=unique)
    check(report)
    if args.replay:
        require(replay() == report, "Still price history differs")
    print("Still price history verified.")


if __name__ == "__main__":
    main()
