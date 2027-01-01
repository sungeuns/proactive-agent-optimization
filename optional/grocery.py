"""Paired price movements from two public, fixed observation panels."""

import argparse
import csv
import hashlib
import io
import json
import re
from bisect import bisect_left
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "artifacts" / "prices-grocery"
REPORT = ROOT / "results" / "grocery.json"
MALAYSIA = SOURCES / "pricecatcher_2025-01.csv"
ONLINE = SOURCES / "market.zip"
PRICE = re.compile(r"(\d+)(?:\.(\d{1,2}))?")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def record(slot, item, site, text, counts):
    """Keep one positive price, discarding ambiguous cells before any comparison."""
    counts["cells"] += 1
    value = PRICE.fullmatch(text)
    if value:
        amount = 100 * int(value[1]) + int((value[2] or "").ljust(2, "0"))
    elif text in ("NaN", ""):
        amount = 0
    else:
        raise ValueError("Unexpected price precision")
    counts["missing_or_zero"] += int(amount == 0)
    prices = slot[item]
    if site in prices:
        counts["duplicates"] += 1
        amount = 0
    prices[site] = amount


def groceries():
    with (SOURCES / "lookup_item.csv").open(encoding="utf-8-sig") as f:
        lookup = list(csv.DictReader(f))
    if len({r["item_code"] for r in lookup}) != len(lookup):
        raise ValueError("Conflicting item mapping")
    items = {r["item_code"] for r in lookup if r["item_group"] == "BARANGAN SEGAR"}
    slots = [defaultdict(dict) for _ in range(31)]
    calendar = {f"2025-01-{i + 1:02d}": s for i, s in enumerate(slots)}
    counts = Counter(duplicates=0)
    with MALAYSIA.open(encoding="utf-8-sig") as f:
        rows = csv.reader(f)
        if next(rows) != ["date", "premise_code", "item_code", "price"]:
            raise ValueError("PriceCatcher schema changed")
        for day, site, item, price in rows:
            counts["source_rows"] += 1
            if item in items:
                record(calendar[day], int(item), int(site), price, counts)
    meta = {
        "file_sha256": digest(MALAYSIA.read_bytes()),
        "fresh_codes": len(items),
        "fresh_codes_sha256": digest("\n".join(sorted(items)).encode()),
        "empty_days_of_month": [k + 1 for k, v in enumerate(slots) if not v],
        "source": counts,
    }
    return analyze(slots, meta, (1,))


def appliances():
    # Preserve the publisher's wall labels. No offset is given in this panel.
    start = datetime(2015, 7, 24, 1)  # noqa: DTZ001
    slots = [defaultdict(dict) for _ in range(81 * 4)]
    counts = Counter(duplicates=0)
    hashes = []
    seller_columns = None
    with ZipFile(ONLINE) as archive:
        members = sorted(
            name
            for name in archive.namelist()
            if re.fullmatch("prices/[0-9]+[.]csv", name)
        )
        if len(set(members)) != 30 or len(members) != 30:
            raise ValueError("Unexpected number of online products")
        for item, name in enumerate(members):
            if archive.getinfo(name).file_size > 2 * 2**20:
                raise ValueError("Unexpected price matrix size")
            data = archive.read(name)
            hashes.append(digest(data))
            rows = csv.reader(io.StringIO(data.decode()), delimiter=";")
            label, *codes = next(rows)
            sites = list(map(int, codes))
            if label.strip() != "timestamp" or len(set(sites)) != len(sites):
                raise ValueError("Unexpected seller columns")
            if seller_columns is not None and sites != seller_columns:
                raise ValueError("Inconsistent seller columns")
            seller_columns = sites
            for i, (slot, row) in enumerate(zip(slots, rows, strict=True)):
                expected = start + timedelta(hours=6 * i)
                if row[0].strip() != expected.strftime("%d/%m/%y %H:%M"):
                    raise ValueError("Online observation grid changed")
                for site, price in zip(sites, row[1:], strict=True):
                    record(slot, item, site, price.strip(), counts)
    meta = {
        "price_tables_sha256": digest("\n".join(hashes).encode()),
        "first_label": start.isoformat(),
        "last_label": (start + timedelta(hours=6 * (len(slots) - 1))).isoformat(),
        "source": counts,
    }
    panel = analyze(slots, meta, (1, 4))
    panel["rechecks"] = evaluate(slots, split=54 * 4)
    return panel


def positive(slot):
    return {
        (item, site): price
        for item, prices in slot.items()
        for site, price in prices.items()
        if price
    }


def seller_history(training):
    """Only fully observed training transitions. Shrink toward the pooled rate."""
    counts, rises = Counter(), Counter()
    before = {}
    for slot in training:
        now = positive(slot)
        for key, price in now.items():
            if key in before:
                counts[key[1]] += 1
                rises[key[1]] += price * 10 >= before[key] * 11
        before = now
    pooled = sum(rises.values()) / max(1, sum(counts.values()))
    rates = {s: (rises[s] + 100 * pooled) / (n + 100) for s, n in counts.items()}
    return rates, pooled


def choose(index, previous, now, history):
    """No future price, outcome or seller availability enters selection."""
    rates, pooled = history
    dropped = {k for k, v in now.items() if v * 10 <= previous.get(k, 0) * 9}
    neutral = sorted(now, key=lambda k: digest(f"v1/{index}/{k[0]}/{k[1]}".encode()))
    historical = sorted(neutral, key=lambda k: -rates.get(k[1], pooled))
    budget = len(now) // 10
    orders = {"lottery": neutral, "seller": historical}
    orders["drop"] = sorted(neutral, key=lambda k: k not in dropped)
    orders["combined"] = sorted(historical, key=lambda k: k not in dropped)
    return {name: set(order[:budget]) for name, order in orders.items()}, dropped


def evaluate(slots, split):
    history = seller_history(slots[:split])
    previous = positive(slots[split - 1])
    totals = Counter()
    arms = defaultdict(Counter)
    blocks = defaultdict(Counter)
    expected = 0
    for i in range(split, len(slots) - 1):
        now = positive(slots[i])
        selected, drops = choose(i, previous, now, history)
        later = positive(slots[i + 1])
        missing = now.keys() - later.keys()
        rising = {k for k, p in now.items() if later.get(k, 0) * 10 >= p * 11}
        budget = len(now) // 10
        block = blocks[str(1 + (i - split) // 36)]
        block.update(slots=1, budget=budget, rises=len(rising))
        expected += len(rising) * budget / max(1, len(now))
        totals.update(
            slots=1,
            candidates=len(now),
            budget=budget,
            missing=len(missing),
            rises=len(rising),
            recent_drops=len(drops),
            rises_after_drop=len(rising & drops),
        )
        for arm, picks in selected.items():
            if len(picks) != budget:
                raise ValueError("Unequal recheck budget")
            hits = picks & rising
            block[arm] += len(hits)
            arms[arm].update(
                checks=len(picks),
                detected=len(hits),
                missed=len(rising - hits),
                missing=len(missing & picks),
                nonrises=len(picks - missing - rising),
            )
            for reference in ("lottery", "seller"):
                baseline = selected[reference] & rising
                arms[arm]["gained_vs_" + reference] += len(hits - baseline)
                arms[arm]["lost_vs_" + reference] += len(baseline - hits)
                arms[arm]["new_unknown_vs_" + reference] += len(
                    (picks - selected[reference]) & missing
                )
                arms[arm]["displaced_unknown_vs_" + reference] += len(
                    (selected[reference] - picks) & missing
                )
        previous = now
    return {
        "train_slots": split,
        "test": totals,
        "arms": arms,
        "nine_day_blocks": blocks,
        "uniform_expected_detected": round(expected, 6),
    }


def match(drops, stable, exact=False):
    """Match by the current price alone, without reusing a control within a slot."""
    pool = sorted(stable)
    for now, site in sorted(drops):
        i = bisect_left(pool, (now,))
        options = range(max(0, i - 1), min(len(pool), i + 1))
        if not options:
            break
        best = min(options, key=lambda j: (abs(pool[j][0] - now), pool[j]))
        if abs(pool[best][0] - now) * 10 <= (0 if exact else now):
            yield site, pool.pop(best)[1]


def outcome(stats, old, later, threshold):
    stats["drops"] += 1
    if not later:
        stats["unknown"] += 1
        return
    stats["observed"] += 1
    stats["still_at_threshold"] += later * 100 <= old * (100 - threshold)
    stats["back_to_prior_or_higher"] += later >= old
    stats["back_exactly"] += later == old


def paired(stats, now, then, site, control):
    stats["matched"] += 1
    stats["same_price"] += now[site] == now[control]
    moved = 10 * then.get(site, 0) >= 11 * now[site]
    moved_control = 10 * then.get(control, 0) >= 11 * now[control]
    if not (then.get(site) and then.get(control)):
        stats["incomplete"] += 1
        stats["missing_drop"] += not then.get(site)
        stats["missing_stable"] += not then.get(control)
        stats["observed_drop_rise_in_incomplete"] += moved
        stats["observed_stable_rise_in_incomplete"] += moved_control
        return
    stats["complete"] += 1
    stats["drop_only"] += moved and not moved_control
    stats["stable_only"] += moved_control and not moved
    stats["both"] += moved and moved_control
    stats["neither"] += not moved and not moved_control


def analyze(slots, meta, horizons):
    """Outcome labels use only the requested time slot. Price paths are never filled."""
    series = set()
    affected = set()
    comparisons = Counter()
    outcomes = {str(h): {str(t): Counter() for t in (5, 10, 20)} for h in horizons}
    matches = {str(h): Counter() for h in horizons}
    exact_matches = {str(h): Counter() for h in horizons}
    drops_by_item = Counter()
    matches_by_item = defaultdict(Counter)
    for i, slot in enumerate(slots):
        for item, now in slot.items():
            before = slots[i - 1].get(item, {}) if i else {}
            future = {
                str(h): slots[i + h].get(item, {}) if i + h < len(slots) else {}
                for h in horizons
            }
            stable, drops = [], []
            for site, price in now.items():
                if not price:
                    continue
                series.add((item, site))
                comparisons["positive"] += 1
                old = before.get(site)
                if not old:
                    continue
                comparisons["adjacent"] += 1
                if old == price:
                    stable.append((price, site))
                if price >= old:
                    continue
                comparisons["any_decrease"] += 1
                if price * 10 <= old * 9:
                    drops.append((price, site))
                    affected.add((item, site))
                for t in (5, 10, 20):
                    if price * 100 <= old * (100 - t):
                        for h, then in future.items():
                            outcome(outcomes[h][str(t)], old, then.get(site), t)
            comparisons["unchanged"] += len(stable)
            if not drops:
                continue
            drops_by_item[item] += len(drops)
            for site, control in match(drops, stable):
                for h, then in future.items():
                    paired(matches[h], now, then, site, control)
                    paired(matches_by_item[item, h], now, then, site, control)
            for site, control in match(drops, stable, exact=True):
                for h, then in future.items():
                    paired(exact_matches[h], now, then, site, control)
    largest = max(drops_by_item, key=drops_by_item.get, default=None)
    return {
        **meta,
        "slots": len(slots),
        "series": len(series),
        "items": len({k[0] for k in series}),
        "sites": len({k[1] for k in series}),
        "series_with_10pct_drop": len(affected),
        "items_with_10pct_drop": len({k[0] for k in affected}),
        "observations": comparisons,
        "thresholds_by_lag": outcomes,
        "matched_by_lag": matches,
        "strict_price_match_by_lag": exact_matches,
        "largest_item_drop_count": drops_by_item[largest],
        "without_largest_item_by_lag": {
            h: {k: n - matches_by_item[largest, h][k] for k, n in stats.items()}
            for h, stats in matches.items()
        },
    }


def generate():
    return {"fresh_daily": groceries(), "appliances_six_hourly": appliances()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    report = generate()
    raw = (json.dumps(report, sort_keys=True, indent=2) + "\n").encode()
    if args.check:
        if REPORT.read_bytes() != raw:
            raise SystemExit(
                "Historical price results changed. See research/grocery.md"
            )
    else:
        REPORT.write_bytes(raw)
    print({key: value["matched_by_lag"] for key, value in report.items()})
