"""Replay a short storewide shipping sale on independently witnessed daily prices."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict, deque
from datetime import date, timedelta
from itertools import groupby
from pathlib import Path

from . import catch_renew_relaycart_history as base

OUT = base.OUT.with_name("catch-renew-rateshift-history.json")
PIN = "97f98d70694844d3e06ff8c9b8bf9eb5be63a8b512f4ac9a8984f3bc49c91617"
# (old free threshold, temporary threshold, flat shipping), in hundredths.
RULES = {
    "cosmetics": [(2000, 1500, 300), (1000, 750, 200), (500, 400, 100)],
    "electronics": [(20000, 15000, 1000), (10000, 7500, 500), (5000, 4000, 500)],
}
LAGS = (1, 7)
MARKET = (
    "days",
    "confirmed",
    "inBand",
    "comparisons",
    "carts",
    "unpriced",
    "eligible",
    "skuDays",
    "singleDays",
    "eventDays",
    "peopleDays",
    "peakSku",
    "peakEligible",
    "distinctSku",
    "distinctPeople",
    "fullBytes",
    "bandBytes",
)
COST = (
    "previous",
    "allEdits",
    "bandEdits",
    "arrivals",
    "exits",
    "reprices",
    "withdrawn",
    "newData",
    "editedDays",
    "withCache",
    "same",
    "changed",
    "missing",
    "stableEligible",
    "changedEligible",
    "missingEligible",
    "staleHit",
    "staleFalse",
    "staleWrongPrice",
    "blindHit",
    "stableSkuDays",
    "stableSingleDays",
    "stableEventDays",
    "stablePeakSku",
    "stableDistinctSku",
    "stableDistinctPeople",
    "replacedDays",
    "chosenRows",
    "chosenBytes",
    "allEditBytes",
    "bandEditBytes",
    "retainedFalse",
    "repairedHit",
    "repairedFalse",
    "unknownStale",
)


def need(ok):
    if not ok:
        raise ValueError("Inconsistent shipping change replay")


def spec():
    info = base.credit()
    info["reader"][base.__name__] = hashlib.sha256(
        Path(base.__file__).read_bytes()
    ).hexdigest()
    return {
        "source": info,
        "rules": {key: [list(r) for r in rules] for key, rules in RULES.items()},
        "priorDays": 14,
        "participationPercent": 10,
        "targetPercent": 95,
        "lags": list(LAGS),
    }


def sale(price, rule):
    old, low, _ = rule
    return low <= price < old


def eligible(price, cap, rule):
    # Immediately before and after the shipping change the SKU price is identical.
    return sale(price, rule) and price <= cap < price + rule[2]


def budget(added, rule):
    return (added + (rule[2] if added < rule[0] else 0)) * 95 // 100


def byte_count(items, rule, mode):
    # The envelope describes a single known baseline, domestic delivery and one item.
    # IDs, prices and any per-person data are never persisted.
    body = [mode, *rule, sorted(items.items())]
    return len(json.dumps(body, separators=(",", ":")).encode("ascii"))


def patches(past, latest, rule, tally):
    """The seller sees no interest lists. Removal is also a record."""
    edits = {}
    changed = {}
    tally["previous"] += len(past)
    for sku in past.keys() | latest.keys():
        p = past.get(sku, 0)
        q = latest.get(sku, 0)
        if p == q:
            continue
        changed[sku] = q
        a, b = sale(p, rule), sale(q, rule)
        if a or b:
            edits[sku] = q if b else 0
            tally["arrivals" if not a else "exits" if not b else "reprices"] += 1
            tally["withdrawn"] += not q
            tally["newData"] += not p
    tally["allEdits"] += len(changed)
    tally["bandEdits"] += len(edits)
    tally["editedDays"] += bool(edits)
    return changed, edits


def update(t, sku, price, cap, rule, past, changed, edits):
    p = past.get(sku, 0)
    stale = eligible(p, cap, rule)
    fixed = eligible(edits.get(sku, p), cap, rule)
    truth = eligible(price, cap, rule)
    need(fixed == truth)
    if not price:
        t["unknownStale"] += stale
        return
    category = "missing" if not p else "same" if p == price else "changed"
    t["withCache"] += bool(p)
    t[category] += 1
    if truth:
        t["stableEligible" if category == "same" else category + "Eligible"] += 1
    # A price-only feed wakes the agent only for an observed SKU edit.
    # New observations count as edits even if the price may not be new.
    if sku in changed:
        t["blindHit"] += truth
    t["staleHit"] += truth and stale
    t["staleFalse"] += stale and not truth
    t["staleWrongPrice"] += stale and truth and p != price
    # Sending new and repriced in-band rows only fails to remove stale rows.
    retained = edits.get(sku) or p
    t["retainedFalse"] += eligible(retained, cap, rule) and not truth
    t["repairedHit"] += fixed and truth
    t["repairedFalse"] += fixed and not truth


def trial(out, rule, carts, latest, history, ids):
    m = out["market"]
    m["days"] += 1
    m["confirmed"] += len(latest)
    band = {s: q for s, q in latest.items() if sale(q, rule)}
    m["inBand"] += len(band)
    m["fullBytes"] += byte_count(latest, rule, "full")
    size = byte_count(band, rule, "band")
    m["bandBytes"] += size
    views = []
    for lag in LAGS:
        t = out["delta"][str(lag)]
        past = history[-lag]
        changed, edits = patches(past, latest, rule, t)
        views.append((t, past, changed, edits))
        delta_size = byte_count(edits, rule, "diff")
        t["allEditBytes"] += byte_count(changed, rule, "diff")
        t["bandEditBytes"] += delta_size
        t["replacedDays"] += size <= delta_size
        t["chosenBytes"] += min(size, delta_size)
        t["chosenRows"] += len(band) if size <= delta_size else len(edits)
    people = set()
    hits = Counter()
    for sku, owner, added in carts:
        price = latest.get(sku, 0)
        cap = budget(added, rule)
        m["carts"] += 1
        if not price:
            m["unpriced"] += 1
        else:
            m["comparisons"] += 1
            if eligible(price, cap, rule):
                hits[sku] += 1
                people.add(owner)
                for lag in LAGS:
                    if history[-lag].get(sku) == price:
                        ids[2][lag][1].add(owner)
        for t, past, changed, edits in views:
            update(t, sku, price, cap, rule, past, changed, edits)
    for lag in LAGS:
        t = out["delta"][str(lag)]
        stable = [sku for sku in hits if latest[sku] == history[-lag].get(sku)]
        ids[2][lag][0].update(stable)
        t["stableSkuDays"] += len(stable)
        t["stableSingleDays"] += sum(hits[s] == 1 for s in stable)
        t["stableEventDays"] += bool(stable)
        t["stablePeakSku"] = max(t["stablePeakSku"], len(stable))
    m["eligible"] += hits.total()
    m["skuDays"] += len(hits)
    m["peopleDays"] += len(people)
    m["eventDays"] += bool(hits)
    m["singleDays"] += sum(v == 1 for v in hits.values())
    m["peakSku"] = max(m["peakSku"], len(hits))
    m["peakEligible"] = max(m["peakEligible"], hits.total())
    ids[0].update(hits.keys())
    ids[1].update(people)


def empty():
    return {
        "market": base.counts(MARKET),
        "delta": {str(l): base.counts(COST) for l in LAGS},
    }


def candidates(active, touched, index):
    return [
        (sku, owner, p)
        for (sku, owner), (d, p) in active.items()
        if index - 14 <= d < index and p and (sku, owner) not in touched
    ]


def simulate(store, events):
    history = deque(maxlen=max(LAGS))
    active = {}
    rules = RULES[store]
    panels = [empty() for _ in rules]
    distinct = [(set(), set(), {lag: (set(), set()) for lag in LAGS}) for _ in rules]
    start = date.fromisoformat(base.START[store])
    for index, (day, group) in enumerate(groupby(events, lambda r: r[0])):
        need(day == (start + timedelta(days=index)).isoformat())
        # No intervention on the first 14 days. Each sale is an independent scenario.
        active = {k: v for k, v in active.items() if v[0] >= index - 14}
        touched = set()
        visits = defaultdict(list)
        for _, sku, clock, owner, event, amount in group:
            key = (sku, owner)
            if event == 0:
                visits[sku].append((clock, owner, event, amount))
            if key in active:
                touched.add(key)
            if event >= 2:
                active.pop(key, None)
            elif event == 1 and base.draw(store, owner)[0] < 10:
                active[key] = (index, amount)
        latest = {}
        for sku, records in visits.items():
            value = base.changes(records, None)[0]
            if value:
                latest[sku] = value
        if index >= 14:
            group = candidates(active, touched, index)
            for panel, rule, ids in zip(panels, rules, distinct, strict=True):
                trial(panel, rule, group, latest, history, ids)
        history.append(latest)
    need(day == base.STOP[store])
    for panel, (skus, users, stable) in zip(panels, distinct, strict=True):
        for lag, (items, people) in stable.items():
            row = panel["delta"][str(lag)]
            row["stableDistinctSku"] = len(items)
            row["stableDistinctPeople"] = len(people)
        panel["market"]["distinctSku"] = len(skus)
        panel["market"]["distinctPeople"] = len(users)
    return panels


def measure(folder):
    report = {"spec": spec(), "stores": {}}
    for store in base.FILES:
        out = {"files": {}}
        out["panels"] = simulate(store, base.rows(folder, store, out))
        report["stores"][store] = out
    return report


def validate_panel(panel, days):
    need(
        set(panel) == {"market", "delta"} and set(panel["delta"]) == set(map(str, LAGS))
    )
    m = panel["market"]
    base.integers(m, MARKET)
    need(m["days"] == days and m["inBand"] <= m["confirmed"])
    need(m["carts"] == m["comparisons"] + m["unpriced"])
    hits = m["eligible"]
    need(m["singleDays"] <= m["skuDays"] <= min(m["inBand"], hits))
    need(m["eventDays"] <= days and m["eventDays"] <= m["peopleDays"] <= hits)
    need(m["peakSku"] <= m["peakEligible"] <= hits <= m["comparisons"])
    need(
        m["peakSku"]
        <= m["distinctSku"]
        <= m["skuDays"]
        <= m["eventDays"] * m["peakSku"]
    )
    need(
        m["distinctPeople"] <= m["peopleDays"]
        and hits <= m["eventDays"] * m["peakEligible"]
    )
    need(m["inBand"] <= m["bandBytes"] <= m["fullBytes"])
    for t in panel["delta"].values():
        base.integers(t, COST)
        need(t["bandEdits"] == t["arrivals"] + t["exits"] + t["reprices"])
        need(t["arrivals"] + t["reprices"] <= m["inBand"])
        need(t["withdrawn"] <= t["exits"] and t["newData"] <= t["arrivals"])
        need(t["editedDays"] <= days and t["replacedDays"] <= days)
        need(
            t["editedDays"]
            <= t["bandEdits"]
            <= t["allEdits"]
            <= m["confirmed"] + t["previous"]
        )
        need(t["chosenRows"] <= m["inBand"] + t["bandEdits"])
        need(t["chosenBytes"] <= t["bandEditBytes"] <= t["allEditBytes"])
        need(t["chosenBytes"] <= m["bandBytes"])
        need(
            t["withCache"]
            == t["same"] + t["changed"]
            == m["comparisons"] - t["missing"]
        )
        need(t["stableEligible"] <= t["same"] and t["changedEligible"] <= t["changed"])
        need(t["missingEligible"] <= t["missing"])
        need(t["blindHit"] == t["changedEligible"] + t["missingEligible"])
        need(t["stableEligible"] + t["blindHit"] == hits == t["repairedHit"])
        need(t["repairedFalse"] == 0 and t["unknownStale"] <= m["unpriced"])
        need(t["staleHit"] == t["stableEligible"] + t["staleWrongPrice"])
        need(t["staleWrongPrice"] <= t["changedEligible"])
        need(
            t["retainedFalse"] <= t["staleFalse"] <= t["changed"] - t["changedEligible"]
        )
        need(t["stableDistinctPeople"] <= min(m["distinctPeople"], t["stableEligible"]))
        need(t["stablePeakSku"] <= t["stableDistinctSku"] <= m["distinctSku"])
        need(t["stableEventDays"] <= m["eventDays"])
        need(t["stableSingleDays"] <= m["singleDays"])
        need(
            t["stableSingleDays"]
            <= t["stableSkuDays"]
            <= min(m["skuDays"], t["stableEligible"])
        )
        need(
            t["stableDistinctSku"]
            <= t["stableSkuDays"]
            <= t["stableEventDays"] * t["stablePeakSku"]
        )


def validate(data):
    need(set(data) == {"stores", "spec"} and data["spec"] == spec())
    need(set(data["stores"]) == set(RULES))
    reference = json.loads(base.OUT.read_bytes())["stores"]
    for store, row in data["stores"].items():
        need(
            set(row) == {"files", "panels"}
            and row["files"] == reference[store]["files"]
        )
        days = (
            (
                date.fromisoformat(base.STOP[store])
                - date.fromisoformat(base.START[store])
            ).days
            + 1
            - 14
        )
        need(len(row["panels"]) == len(RULES[store]))
        for panel in row["panels"]:
            validate_panel(panel, days)
            for key in ("carts", "comparisons", "unpriced", "confirmed"):
                need(panel["market"][key] == row["panels"][0]["market"][key])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    parser.add_argument(
        "--archives", type=Path, default=OUT.parents[2] / "artifacts/rees46"
    )
    args = parser.parse_args()
    raw = OUT.read_bytes()
    need(hashlib.sha256(raw).hexdigest() == PIN)
    data = json.loads(raw)
    validate(data)
    if args.replay:
        need(data == measure(args.archives))
    for store, row in data["stores"].items():
        p = row["panels"][0]
        print(
            store,
            p["market"]["eligible"],
            "opportunities,",
            p["delta"]["1"]["stableEligible"],
            "at yesterday's observed unit price",
        )


if __name__ == "__main__":
    main()
