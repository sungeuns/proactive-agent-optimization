"""Causal spot checks and paid catalog refreshes on daily PriceCatcher records."""

import argparse
import hashlib
import json
import random
from collections import Counter, defaultdict

from tools.sale_times import require, unique

from . import still_history as archive

PLAN = archive.ROOT / "research/gauge-history-plan.ko.md"
PIN = "677bd1252a0d942879d22cc5e2374433c8dccd225dce9437eb07cdb2096ea1d7"
FOLLOW = archive.ROOT / "research/gauge-history-follow-plan.ko.md"
FOLLOW_PIN = "c674297cf9750a22255ecf6e93776510581654ae71f68ee898bea4e178bfedea"
OUT = archive.ROOT / "results/gauge-history.json"
LEARN = tuple(m for m in archive.MONTHS if m not in archive.HOLDOUT)
QUOTAS = (1, 2, 4)
MODES = ("probes", "change", "decrease", "unlimited")
FIXED = ("first", "cycle", "prior", "prior_cycle", "companion")
RANDOM = ("random_fixed", "random_daily")
CONTROLS = ("calendar", "spread", "spread_prior")
REPEATS = 8
STEPS = 12
SMOOTH = 20
SCALE = 1_000_000
METRICS = (
    "reads",
    "sweeps",
    "triggered",
    "empty",
    "extra",
    "first",
    "clean",
    "episode",
)


def catalogs(month, info):
    start, shops, earlier = archive.grocery(month)
    # The first consecutive window also starts on the first recorded day.
    with (archive.GROCERY / f"pricecatcher_{month}.csv").open("rb") as f:
        next(f)
        require(int(next(f)[8:10]) == start)
    info.update(
        start_day=start,
        small_stores=0,
        small_items=0,
        stores=0,
        items=0,
        first=0,
        clean=0,
        no_event=0,
        by_day=[0] * STEPS,
    )
    for store, items in sorted(shops.items()):
        ids = [sku for sku in sorted(items) if (store, sku) in earlier]
        if len(ids) < 10:
            if ids:
                info["small_stores"] += 1
                info["small_items"] += len(ids)
            continue
        rows = list(zip(*(items[i] for i in ids), strict=True))
        first, clean, ongoing = truth(rows)
        info["stores"] += 1
        info["items"] += len(ids)
        info["no_event"] += not any(first)
        for t, hit in enumerate(first):
            info["first"] += hit.bit_count()
            info["clean"] += clean[t].bit_count()
            info["by_day"][t] += hit.bit_count()
        yield store, ids, rows, (first, clean, ongoing)


def truth(rows, deep=False):
    """Outcome labels only. First lower observation and its continuous low run."""
    first, clean, ongoing = [], [], []
    seen = active = 0
    for t, today in enumerate(rows[1:], 1):
        lower = sum(
            1 << i
            for i, p in enumerate(today)
            if p is not None and (10 * p <= 9 * rows[0][i] if deep else p < rows[0][i])
        )
        new = lower & ~seen
        seen |= lower
        first.append(new)
        clean.append(
            new & sum(1 << i for i, p in enumerate(rows[t - 1]) if p is not None)
        )
        active = (active & lower) | new
        ongoing.append(active)
    return first, clean, ongoing


def learn(stats, ids, rows, first):
    """Training panels only. Companion score uses the share of new cuts on edit days."""
    share = [hit.bit_count() * SCALE // len(ids) for hit in first]
    ever = sum(first)  # first-arrival masks are disjoint
    for i, sku in enumerate(ids):
        counts = stats[sku]
        counts[0] += 1
        counts[1] += SCALE * ((ever >> i) & 1)
        counts[2] += sum(s for t, s in enumerate(share) if rows[t][i] != rows[t + 1][i])
        for t, hit in enumerate(first):
            counts[3 + t] += SCALE * ((hit >> i) & 1)


def rates(stats, column):
    mean = sum(c[column] for c in stats.values()) // sum(c[0] for c in stats.values())
    return mean, {
        sku: (c[column] + SMOOTH * mean) // (c[0] + SMOOTH) for sku, c in stats.items()
    }


def rank(ids, model):
    mean, scores = model
    return sorted(range(len(ids)), key=lambda i: (-scores.get(ids[i], mean), ids[i]))


def calendar(days):
    return [
        max(range(offset, offset + 6), key=days.__getitem__) + 1 for offset in (0, 6)
    ]


def rotate(order, total):
    """Spread total rows exactly, without repeats within a day."""
    n = len(order)
    return [
        tuple(order[i % n] for i in range(d * total // STEPS, (d + 1) * total // STEPS))
        for d in range(STEPS)
    ]


def samples(ids, models, month, store):
    order = list(range(len(ids)))
    prior, companion = (rank(ids, m) for m in models)
    # Prefixes share the same ordering at all three budgets.
    randoms = []
    for trial in range(REPEATS):
        rng = random.Random(f"gauge-1/{month}/{store}/{trial}")
        randoms.append([rng.sample(order, max(QUOTAS)) for _ in range(STEPS)])
    for k in QUOTAS:
        total = k * STEPS + 2 * (len(ids) - k)
        rr = rotate(order, k * STEPS)
        fixed = {
            "first": [order[:k]] * STEPS,
            "cycle": rr,
            "prior": [prior[:k]] * STEPS,
            "prior_cycle": rotate(prior, k * STEPS),
            "companion": [companion[:k]] * STEPS,
        }
        for name, draws in fixed.items():
            yield k, name, 0, draws, MODES
        for j, seq in enumerate(randoms):
            yield k, "random_fixed", j, [seq[0][:k]] * STEPS, MODES
            yield k, "random_daily", j, [a[:k] for a in seq], MODES
        yield k, "calendar", 0, rr, ("calendar",)
        yield k, "spread", 0, rotate(order, total), ("probes",)
        yield k, "spread_prior", 0, rotate(prior, total), ("probes",)


def sweeps(rows, draws, mode, dates):
    """Decide before reading unprobed prices. Keep only observations actually made."""
    if mode == "probes":
        return 0, 0
    if mode == "calendar":
        return sum(1 << (day - 1) for day in dates), 0
    require(mode in ("change", "decrease", "unlimited"))
    lower_only = mode == "decrease"
    last = list(rows[0])
    scanned = fired = 0
    for t, draw in enumerate(draws):
        if t % 6 == 0:
            available = True
        current = rows[t + 1]
        changes = False
        for i in draw:
            p = current[i]
            if lower_only and p is None:
                continue
            changes |= (p < last[i]) if lower_only else (p != last[i])
            last[i] = p
        if available and (changes or (mode != "unlimited" and t % 6 == 5)):
            scanned |= 1 << t
            fired += int(changes)
            available = mode == "unlimited"
            if lower_only:
                for i, p in enumerate(current):
                    if p is not None:
                        last[i] = p
            else:
                last = list(current)
    return scanned, fired


def score(labels, n, masks, scanned, fired):
    first, clean, ongoing = labels
    reads = extras = empty = timely = confirmed_prior = found = 0
    for t, mask in enumerate(masks):
        if scanned & (1 << t):
            extra = (first[t] & ~mask).bit_count()
            extras += extra
            empty += extra == 0
            reads += n
            mask = (1 << n) - 1
        else:
            reads += mask.bit_count()
        timely += (mask & first[t]).bit_count()
        confirmed_prior += (mask & clean[t]).bit_count()
        found |= mask & ongoing[t]
    return (
        reads,
        scanned.bit_count(),
        fired,
        empty,
        extras,
        timely,
        confirmed_prior,
        found.bit_count(),
    )


def assess(ledger, ids, rows, labels, models, month, store, dates):
    for k, name, repeat, draws, modes in samples(ids, models, month, store):
        masks = [sum(1 << i for i in day) for day in draws]
        for mode in modes:
            scanned, fired = sweeps(rows, draws, mode, dates)
            values = score(labels, len(ids), masks, scanned, fired)
            key = name if name in CONTROLS else f"{name}_{mode}"
            line = ledger[str(k)][key][repeat]
            for i, v in enumerate(values):
                line[i] += v


def blanks():
    return {
        str(k): {
            **{
                f"{name}_{mode}": [
                    [0] * len(METRICS) for _ in range(REPEATS if name in RANDOM else 1)
                ]
                for name in (*FIXED, *RANDOM)
                for mode in MODES
            },
            **{name: [[0] * len(METRICS)] for name in CONTROLS},
        }
        for k in QUOTAS
    }


def daily_draws(rows, orders, total, dates):
    """Prioritize products never seen low on *this policy's* earlier reads."""
    observed = set()
    schedule = []
    for d, order in enumerate(orders, 1):
        count = d * total // STEPS - (d - 1) * total // STEPS
        chosen = sorted(order, key=observed.__contains__)[:count]
        schedule.append(chosen)
        for i in order if d in dates else chosen:
            p = rows[d][i]
            if p is not None and p < rows[0][i]:
                observed.add(i)
    return schedule


def explore(ledger, ids, rows, labels, prior_model, daily, categories, dates, free):
    n = len(ids)
    prior = rank(ids, prior_model)
    diverse = []
    groups = set()
    for i in prior:
        group = categories.get(ids[i])
        if group not in groups:
            diverse.append(i)
            groups.add(group)
    diverse.extend(i for i in prior if i not in diverse)
    orders = [rank(ids, model) for model in daily]
    designs = {
        "prior": ([prior[:2]] * STEPS, "change", dates),
        "by_category": ([diverse[:2]] * STEPS, "change", dates),
        "calendar": (rotate(list(range(n)), 24), "calendar", dates),
        "calendar_prior": (rotate(prior, 24), "calendar", dates),
        "daily_only": (daily_draws(rows, orders, 24, ()), "probes", ()),
        "calendar_daily": (daily_draws(rows, orders, 24, dates), "calendar", dates),
        "free_daily": (daily_draws(rows, orders, 24, free), "calendar", free),
        "spread_daily": (daily_draws(rows, orders, 24 + 2 * (n - 2), ()), "probes", ()),
    }
    deep = truth(rows, deep=True)
    for target, outcomes in (("any", labels), ("ten_percent", deep)):
        bucket = ledger.setdefault(target, {"first": 0, "clean": 0, "methods": {}})
        bucket["first"] += sum(m.bit_count() for m in outcomes[0])
        bucket["clean"] += sum(m.bit_count() for m in outcomes[1])
        for name, (draws, mode, dates_used) in designs.items():
            masks = [sum(1 << i for i in day) for day in draws]
            scanned, fired = sweeps(rows, draws, mode, dates_used)
            values = score(outcomes, n, masks, scanned, fired)
            row = bucket["methods"].setdefault(name, [0] * len(METRICS))
            for j, value in enumerate(values):
                row[j] += value


def replay():
    meta = {}
    stats = defaultdict(lambda: [0] * (3 + STEPS))
    days = Counter()
    for month in LEARN:
        meta[month] = {}
        for _, ids, rows, (first, _, _) in catalogs(month, meta[month]):
            learn(stats, ids, rows, first)
        days.update(dict(enumerate(meta[month]["by_day"])))
    dates = calendar(days)
    models = (rates(stats, 1), rates(stats, 2))
    # Descriptive examples only. These are public item codes, never store IDs.
    ranked = sorted(stats, key=lambda k: (-models[0][1][k], k))[:5]
    selected = Counter()
    free = sorted(i + 1 for i in sorted(range(STEPS), key=lambda i: -days[i])[:2])
    daily = [rates(stats, 3 + i) for i in range(STEPS)]
    categories = archive.categories()
    follow = {}
    evals = {}
    for month in archive.HOLDOUT:
        meta[month] = {}
        ledger = evals[month] = blanks()
        follow[month] = {}
        unseen = 0
        for store, ids, rows, labels in catalogs(month, meta[month]):
            unseen += sum(sku not in stats for sku in ids)
            selected.update(ids[i] for i in rank(ids, models[0])[:2])
            assess(ledger, ids, rows, labels, models, month, store, dates)
            explore(
                follow[month],
                ids,
                rows,
                labels,
                models[0],
                daily,
                categories,
                dates,
                free,
            )
        meta[month]["unseen"] = unseen
    return {
        "plan_sha256": PIN,
        "files_sha256": archive.MONTHS,
        "training": list(LEARN),
        "dates": dates,
        "months": meta,
        "columns": list(METRICS),
        "results": evals,
        "exploratory": {
            "plan_sha256": FOLLOW_PIN,
            "lookup": archive.LOOKUP,
            "free_dates": free,
            "training_examples": [
                {
                    "code": sku,
                    "observations": stats[sku][0],
                    "first": stats[sku][1] // SCALE,
                    "score_ppm": models[0][1][sku],
                    "selected_in_top_two": selected[sku],
                }
                for sku in ranked
            ],
            "results": follow,
        },
    }


def check_rows(info, tables):
    template = blanks()
    require(tables.keys() == template.keys())
    n, stores = info["items"], info["stores"]
    for quota, methods in tables.items():
        k = int(quota)
        daily = k * STEPS * stores
        budget = daily + 2 * (n - k * stores)
        require(methods.keys() == template[quota].keys())
        for name, runs in methods.items():
            require(len(runs) == len(template[quota][name]))
            base, _, mode = name.rpartition("_")
            for trial, row in enumerate(runs):
                require(all(type(v) is int and v >= 0 for v in row))
                reads, full, fired, empty, extra, first, clean, episode = row
                require(reads <= STEPS * n)
                require(fired <= full <= STEPS * stores)
                require(empty <= full and full - empty <= extra)
                require(clean <= first <= episode <= info["first"])
                require(clean <= info["clean"])
                require(first - clean <= info["first"] - info["clean"])
                if name.startswith("spread") or mode == "probes":
                    require(reads == (budget if name.startswith("spread") else daily))
                    require(full == fired == empty == extra == 0)
                    continue
                if mode == "unlimited":
                    require(fired == full and reads >= daily + (10 - k) * full)
                else:
                    require(full == 2 * stores and reads == budget)
                base = "cycle" if name == "calendar" else base
                probe = methods[f"{base}_probes"][trial]
                require(first == probe[5] + extra and episode >= probe[7])


def check(report):
    require(
        report["plan_sha256"] == PIN == hashlib.sha256(PLAN.read_bytes()).hexdigest()
    )
    require(report["files_sha256"] == archive.MONTHS)
    require(report["training"] == list(LEARN))
    require(report["columns"] == list(METRICS))
    require(set(report["months"]) == set(archive.MONTHS))
    require(set(report["results"]) == set(archive.HOLDOUT))
    previous = json.loads(archive.OUT.read_text(), object_pairs_hook=unique)
    days = Counter()
    for month, info in report["months"].items():
        prior = previous["months"][month]
        require(info["start_day"] == prior["start_day"])
        require(info["stores"] + info["small_stores"] == prior["frequent"]["catalogs"])
        require(
            info["items"] + info["small_items"]
            == prior["frequent"]["cost"]["item"]["scopes"]
        )
        require(sum(info["by_day"]) == info["first"] <= info["items"])
        require(len(info["by_day"]) == STEPS)
        require(0 <= info["no_event"] <= info["stores"])
        if month in LEARN:
            days.update(dict(enumerate(info["by_day"])))
        else:
            check_rows(info, report["results"][month])
    require(report["dates"] == calendar(days))
    follow = report["exploratory"]
    require(
        follow["plan_sha256"]
        == FOLLOW_PIN
        == hashlib.sha256(FOLLOW.read_bytes()).hexdigest()
    )
    require(follow["lookup"] == archive.LOOKUP)
    examples = follow["training_examples"]
    require(len({r["code"] for r in examples}) == len(examples) == 5)
    mean = (
        sum(days.values()) * SCALE // sum(report["months"][m]["items"] for m in LEARN)
    )
    for item in examples:
        require(0 <= item["first"] <= item["observations"])
        require(
            item["score_ppm"]
            == (item["first"] * SCALE + SMOOTH * mean)
            // (item["observations"] + SMOOTH)
        )
    require(
        follow["free_dates"]
        == sorted(i + 1 for i in sorted(range(STEPS), key=lambda i: -days[i])[:2])
    )
    require(set(follow["results"]) == set(archive.HOLDOUT))
    for month, comparisons in follow["results"].items():
        info = report["months"][month]
        primary = report["results"][month]["2"]
        any_cut = comparisons["any"]
        require(info["first"] == any_cut["first"] and info["clean"] == any_cut["clean"])
        require(any_cut["methods"]["prior"] == primary["prior_change"][0])
        require(any_cut["methods"]["calendar"] == primary["calendar"][0])
        require(0 <= comparisons["ten_percent"]["first"] <= any_cut["first"])
        for bucket in comparisons.values():
            for name, row in bucket["methods"].items():
                require(
                    len(row) == len(METRICS)
                    and all(type(v) is int and v >= 0 for v in row)
                )
                require(row[:3] == any_cut["methods"][name][:3])
                require(
                    row[0]
                    == (
                        24 * info["stores"]
                        if name == "daily_only"
                        else primary["calendar"][0][0]
                    )
                )
                require(row[6] <= row[5] <= row[7] <= bucket["first"])
                require(
                    row[6] <= bucket["clean"] and row[3] <= row[1] and row[4] <= row[5]
                )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay", action="store_true", help="Recompute from eight local CSVs"
    )
    args = parser.parse_args()
    saved = json.loads(OUT.read_text(), object_pairs_hook=unique)
    check(saved)
    if args.replay:
        require(replay() == saved, "PriceCatcher sweep replay differs")
    print("Gauge history verified.")


if __name__ == "__main__":
    main()
