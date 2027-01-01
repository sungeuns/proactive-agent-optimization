"""Daily check calendars. Use --replay only with the three local source archives."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict

from tools.sale_times import require, unique

from . import pricewindow_panel as panel
from .aisle_panel import bucket, fnv

OUT = panel.OUT.with_name("when-panel.json")
PIN = "af6277d7b04b78f72adb4dc322c785ad0ab85e3699054fa5008ed7d2d1164890"
PRIMARY = "c41e726d0178d4bf02c6fe3c760b938c6c9bda588104fc5e4397a127c0143b91"
PARTS = ("1", "4", "16", "64", "256", "item", "market256")
PERIOD = 14
FULL = (1 << PERIOD) - 1
BITS = tuple(1 << i for i in range(PERIOD))
BUDGETS = (1, 2, 4, 7, 14)
REGULAR = ("early", "middle", "market", "store")
SIGNALS = ("anyStoreChange", "itemChange", "lateItemChange")
METHODS = REGULAR + SIGNALS
TARGETS = ("first", "episode", "ever")
FIELDS = (*TARGETS, "checks", "missing")
GROUPS = ("all", "complete")
COUNTS = (
    "registered",
    "eligible",
    "lowerDays",
    "missingDays",
    "firstRunDays",
    "singleDay",
)


def series(initial, observed):
    """An absent price is never carried forward to the current decision."""
    require(len(observed) == PERIOD)
    last = initial
    lower = missing = change = 0
    for bit, price in zip(BITS, observed, strict=True):
        if price is None:
            missing |= bit
            continue
        if price != last:
            change |= bit
        if price < initial:
            lower |= bit
        last = price
    require((lower & -lower) & change == (lower & -lower))
    return lower, missing, change


def first_run(lower):
    first = lower & -lower
    # Adding the first bit carries through the first uninterrupted run of ones.
    return lower & ~(lower + first)


def coverage(weights):
    """Number of histories hit by each possible calendar, via subset sums."""
    n = [0] * (FULL + 1)
    for i, w in weights.items():
        n[i] = w
    for bit in BITS:
        for i in range(FULL + 1):
            if i & bit:
                n[i] += n[i ^ bit]
    return [n[FULL] - n[FULL ^ c] for c in range(FULL + 1)]


def greedy(weights, market):
    left = [(m, w) for m, w in weights.items() if m]
    order = []
    plan = 0
    for _ in BITS:

        def value(bit, left=left, plan=plan):
            gain = sum(w for m, w in left if m & bit)
            return gain, market[plan | bit], -bit

        selected = max((b for b in BITS if b & plan == 0), key=value)
        order.append(selected)
        left = [(m, w) for m, w in left if not m & selected]
        plan |= selected
    return tuple(order)


def train(catalog, history):
    """This function sees days 1..15 only, including the price at registration."""
    require(len(history) == PERIOD + 1)
    stores = defaultdict(Counter)
    total = Counter()
    for key, initial in history[0].items():
        mask, _, _ = series(initial, [row.get(key) for row in history[1:]])
        total[mask] += 1
        stores[catalog[key][0]][mask] += 1
    market = coverage(total)
    return greedy(total, market), {s: greedy(w, market) for s, w in stores.items()}


def oracle(histories):
    targets = {
        "first": lambda mask: mask & -mask,
        "episode": first_run,
        "ever": lambda mask: mask,
    }
    out = {}
    for k, to_target in targets.items():
        weights = Counter()
        for mask, count in histories.items():
            weights[to_target(mask)] += count
        hits = coverage(weights)
        best = Counter()
        for schedule, h in enumerate(hits):
            n = schedule.bit_count()
            if n in BUDGETS:
                best[str(n)] = max(best[str(n)], h)
        out[k] = dict(best)
    return out


def slots(mask):
    """Prefixes after at most 1, 2, 4, 7 and 14 event notifications."""
    picked = 0
    out = []
    for n in BUDGETS:
        while mask and picked.bit_count() < n:
            b = mask & -mask
            picked |= b
            mask ^= b
        out.append(picked)
    return out


def fixed(n):
    return (1 << n) - 1, sum(1 << (((2 * i + 1) * PERIOD) // (2 * n)) for i in range(n))


def prefix(order):
    return [sum(order[:n]) for n in BUDGETS]


def score(plan, lower, run, missing):
    hit = plan & lower
    first_hit = hit & -hit
    used = plan & (2 * first_hit - 1)
    return (
        bool(plan & (lower & -lower)),
        bool(first_hit & run),
        bool(hit),
        used.bit_count(),
        (used & missing).bit_count(),
    )


def rows():
    return {str(n): {m: [0] * len(FIELDS) for m in METHODS} for n in BUDGETS}


def summary(scores, counts, benchmark):
    return {
        **dict(counts),
        "bestShared": benchmark,
        "scores": {
            n: {m: dict(zip(FIELDS, r, strict=True)) for m, r in row.items()}
            for n, row in scores.items()
        },
    }


def sensitivity(records, ids, parts):
    # The instrumented population is fixed at registration, not each day's
    # currently observed prices. Never shrink groups after a successful check.
    groups = defaultdict(list)
    for (store, lower, missing, change), (key, h) in zip(records, ids, strict=True):
        if parts == "item":
            target = key
        elif parts == "market256":
            target = bucket(h, 256)
        else:
            target = (store, h >> 30 if parts == "4" else bucket(h, int(parts)))
        groups[target].append((lower, missing, change))
    emitted = single = 0
    results = {str(n): [0] * (len(FIELDS) + 1) for n in BUDGETS}
    complete = 0
    for group in groups.values():
        mask = 0
        for _, _, changed in group:
            mask |= changed
        emitted += mask.bit_count()
        if len(group) == 1:
            single += mask.bit_count()
        checks = slots(mask)
        for lower, missing, _ in group:
            run = first_run(lower)
            for row, plan in zip(results.values(), checks, strict=True):
                a, b, c, d, e = score(plan, lower, run, missing)
                row[0] += a
                row[1] += b
                row[2] += c
                row[3] += d
                row[4] += e
                if len(group) == 1:
                    row[5] += d
            if not missing:
                complete += d
    return {
        "buckets": len(groups),
        "sent": emitted,
        "singletonSent": single,
        "completeChecks14": complete,
        "scores": {
            n: dict(zip((*FIELDS, "singletonChecks"), r, strict=True))
            for n, r in results.items()
        },
    }


def replay(catalog, days):
    require(len(days) == 30)
    # Freeze every forecast before looking at days 16..29.
    market, stores = train(catalog, days[1:16])
    common = [*zip(*(fixed(n) for n in BUDGETS)), prefix(market)]
    per_store = {store: prefix(order) for store, order in stores.items()}
    ids = [(key, fnv(f"{catalog[key][0]}-{catalog[key][1]}")) for key in days[15]]
    records = []
    shop_changes = defaultdict(int)
    item_signals = 0
    for key, initial in days[15].items():
        store = catalog[key][0]
        lower, missing, change = series(initial, [row.get(key) for row in days[16:]])
        records.append((store, lower, missing, change))
        shop_changes[store] |= change
        item_signals += change.bit_count()
    events = {s: slots(m) for s, m in shop_changes.items()}
    scores = {g: rows() for g in GROUPS}
    counts = {g: Counter(dict.fromkeys(COUNTS, 0)) for g in GROUPS}
    histories = {g: Counter() for g in GROUPS}
    for store, lower, missing, change in records:
        plans = [
            *common,
            per_store[store],
            events[store],
            slots(change),
            slots(change << 1 & FULL),
        ]
        run = first_run(lower)
        groups = GROUPS if missing == 0 else ("all",)
        for g in groups:
            counts[g].update(
                registered=1,
                eligible=int(bool(lower)),
                lowerDays=lower.bit_count(),
                missingDays=missing.bit_count(),
                firstRunDays=run.bit_count(),
                singleDay=int(run.bit_count() == 1),
            )
            histories[g][lower] += 1
        for n, offers in zip(BUDGETS, zip(*plans, strict=True), strict=True):
            for method, plan in zip(METHODS, offers, strict=True):
                a, b, c, d, e = score(plan, lower, run, missing)
                for g in groups:
                    row = scores[g][str(n)][method]
                    row[0] += a
                    row[1] += b
                    row[2] += c
                    row[3] += d
                    row[4] += e
    return dict(
        grouped={p: sensitivity(records, ids, p) for p in PARTS},
        marketOrder=[15 + b.bit_length() for b in market],
        stores=len(shop_changes),
        itemSignals=item_signals,
        storeSignals=sum(m.bit_count() for m in shop_changes.values()),
        **{g: summary(scores[g], counts[g], oracle(histories[g])) for g in GROUPS},
    )


def totals(months):
    def merge(values):
        if type(values[0]) is int:
            require(all(type(x) is int and x >= 0 for x in values))
            return sum(values)
        return {k: merge([v[k] for v in values]) for k in values[0]}

    return merge(
        [
            {k: v for k, v in row.items() if k != "marketOrder"}
            for row in months.values()
        ]
    )


def build():
    months = {}
    for month in panel.prior.PINS:
        catalog, days, _ = panel.load(month)
        months[month] = replay(catalog, days)
        del catalog, days
    return verify({"months": months, "pins": panel.prior.PINS, "total": totals(months)})


def check_record(record):
    require(set(record) == set(COUNTS) | {"bestShared", "scores"})
    registered, eligible, days, missing, run, single = (record[k] for k in COUNTS)
    require(0 <= single <= eligible <= registered)
    require(2 * eligible - single <= run <= days <= PERIOD * registered - missing)
    best = record["bestShared"]
    require(set(best) == set(TARGETS))
    for k in TARGETS:
        require(set(best[k]) == set(map(str, BUDGETS)))
        sequence = [best[k][str(n)] for n in BUDGETS]
        require(sequence == sorted(sequence) and sequence[-1] == eligible)
    require(set(record["scores"]) == set(map(str, BUDGETS)))
    for n in BUDGETS:
        values = record["scores"][str(n)]
        require(set(values) == set(METHODS))
        for method, result in values.items():
            require(set(result) == set(FIELDS))
            first, episode, ever, checks, lost = (result[k] for k in FIELDS)
            require(0 <= first <= episode <= ever <= eligible)
            require(ever + lost <= checks <= n * registered and 0 <= lost <= missing)
            if method in REGULAR:
                require(checks >= ever + (registered - ever) * n)
            if method in ("early", "middle", "market"):
                require(all(result[k] <= best[k][str(n)] for k in TARGETS))
            if n == 14 and method != "lateItemChange":
                require(first == eligible)
        require(values["itemChange"]["missing"] == 0)
        require(values["early"]["first"] <= values["itemChange"]["first"])
        require(values["anyStoreChange"]["first"] <= values["itemChange"]["first"])


def verify(data):
    require(set(data) == {"months", "total", "pins"})
    require(
        data["pins"] == panel.prior.PINS
        and set(data["months"]) == set(panel.prior.PINS)
    )
    require(data["total"] == totals(data["months"]))
    original = panel.OUT.read_bytes()
    require(hashlib.sha256(original).hexdigest() == panel.PIN)
    prior = panel.verify(json.loads(original))["months"]
    for month, row in data["months"].items():
        require(sorted(row["marketOrder"]) == list(range(16, 30)))
        ref = prior[month]["score"]["one"]
        require(
            row["all"]["registered"] == ref["registered"]
            and row["all"]["eligible"] == ref["first"]
            and row["all"]["lowerDays"] == ref["cheaper"]
        )
        require(0 <= row["storeSignals"] <= 14 * row["stores"])
        require(
            row["all"]["eligible"]
            <= row["itemSignals"]
            <= 14 * row["all"]["registered"]
        )
        require(row["complete"]["missingDays"] == 0)
        require(all(row["all"][k] >= row["complete"][k] for k in COUNTS))
        for group in GROUPS:
            check_record(row[group])
        check_groups(row)
    # Retain the same primary measurements after adding the grouped sensitivity.
    primary = {
        m: {k: v for k, v in r.items() if k != "grouped"}
        for m, r in data["months"].items()
    }
    original = {"months": primary, "pins": data["pins"], "total": totals(primary)}
    require(
        hashlib.sha256(
            (json.dumps(original, indent=2, sort_keys=True) + "\n").encode()
        ).hexdigest()
        == PRIMARY
    )
    return data


def check_groups(row):
    grouped = row["grouped"]
    require(set(grouped) == set(PARTS))
    require(grouped["1"]["sent"] == row["storeSignals"])
    require(grouped["item"]["sent"] == row["itemSignals"])
    previous = None
    for mode in PARTS:
        data = grouped[mode]
        require(0 <= data["singletonSent"] <= data["sent"] <= PERIOD * data["buckets"])
        require(data["completeChecks14"] <= data["scores"]["14"]["checks"])
        require(data["scores"]["14"]["first"] == row["all"]["eligible"])
        if mode == "market256":
            previous = None
            require(data["buckets"] <= 256)
        if previous:
            require(data["sent"] >= previous["sent"])
            require(
                data["scores"]["14"]["checks"] <= previous["scores"]["14"]["checks"]
            )
        for n in map(str, BUDGETS):
            value = data["scores"][n]
            require(
                0
                <= value["singletonChecks"]
                <= min(value["checks"], data["singletonSent"])
            )
            require(value["first"] == value["episode"] == value["ever"])
            if previous:
                require(value["first"] >= previous["scores"][n]["first"])
            if mode in ("item", "1"):
                baseline = "itemChange" if mode == "item" else "anyStoreChange"
                require(
                    {k: value[k] for k in FIELDS} == row["all"]["scores"][n][baseline]
                )
                require(
                    data["completeChecks14"]
                    == row["complete"]["scores"]["14"][baseline]["checks"]
                )
        previous = data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--record", action="store_true")
    options.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.record:
        OUT.write_text(json.dumps(build(), indent=2, sort_keys=True) + "\n")
    raw = OUT.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if not args.record:
        require(digest == PIN)
    result = verify(json.loads(raw, object_pairs_hook=unique))
    if args.replay:
        require(build() == result)
    print("When panel", digest, result["total"]["all"]["eligible"])


if __name__ == "__main__":
    main()
