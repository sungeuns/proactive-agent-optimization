"""Holdout assessment for seller histories. See the dated protocol for denominators."""

import sys
from collections import Counter, defaultdict

from . import catch_renew_dailywatch_prices as src

OUT = src.FILE.with_name("catch-renew-dailywatch.json")
need = src.need
PERIODS = (1, 2, 3, 7, 14)


def amounts(row, *, deals=False, swap=False):
    _, a0, b0, days = row
    price = b0 if swap else a0
    out = []
    for d in days:
        if d is None:
            out.append(None)
            continue
        a, b, t, u = d
        if swap:
            a, b, t, u = b, a, u, t
        if deals and (t is None or u != 0):
            out.append(None)
            continue
        out.append((t if deals and t else 2 * a, b))
    return price, out


def sequences(days):
    parts = []
    live = []
    for values in days:
        if values is None:
            if live:
                parts.append(live)
                live = []
        else:
            live.append(values)
    return parts + ([live] if live else [])


def measure(runs, cap, period, first=0):
    """Count individual entries. One check can act on the latest surviving one."""
    found = base = too_short = truncated = visits = entries = changed = total = (
        affordable
    ) = 0
    invented = misaligned = 0
    for run in runs:
        prior = run[0]
        last = prior
        total += len(run)
        affordable += sum(prior) <= cap
        peak_a = prior[0]
        peak_b = prior[1]
        pending = False
        check = first or period
        for i, (a, b) in enumerate(run[1:], 1):
            ok = a + b <= cap
            affordable += ok
            if (a, b) != last:
                changed += 1
            if ok and sum(last) > cap:
                pending = True
                entries += 1
            if pending and not ok:
                too_short += 1
                pending = False
            if i == check:
                visits += 1
                check += period
                if ok:
                    base += sum(prior) > cap
                    found += pending
                    invented += not pending and peak_a + peak_b > cap
                    misaligned += not pending and max(peak_a, a) + max(peak_b, b) > cap
                pending = False
                prior = (a, b)
                peak_a = a
                peak_b = b
            else:
                peak_a = max(peak_a, a)
                peak_b = max(peak_b, b)
            last = (a, b)
        truncated += pending
    need(0 <= base <= found <= entries and found + too_short + truncated == entries)
    return {
        "pairs": 1,
        "pairsWithDays": int(bool(runs)),
        "pairsWithEntry": int(entries > 0),
        "pairsWithGain": int(found > base),
        "days": total,
        "affordable": affordable,
        "runs": len(runs),
        "checks": visits,
        "opportunities": entries,
        "plain": base,
        "history": found,
        "extra": found - base,
        "closed": too_short,
        "tail": truncated,
        "changed": changed,
        "independentHighFalse": invented,
        "includingTodayFalse": misaligned,
    }


def ratio(n, d):
    return round(n / d, 6) if d else None


def finish(t):
    n = t["opportunities"]
    p = t["plain"]
    h = t["history"]
    need(n == h + t["closed"] + t["tail"] and h - p == t["extra"])
    return {
        **t,
        "gain": ratio(h, p),
        "dailyCeiling": ratio(n, p),
        "plainShare": ratio(p, n),
        "historyShare": ratio(h, n),
        "tenfold": h >= 10 * p if p else None,
        "hundredfold": h >= 100 * p if p else None,
    }


def series(block):
    spec = {
        **{f"every{p}": (95, p, 0, False, False) for p in PERIODS},
        **{f"phase{i}": (95, 7, i, False, False) for i in range(1, 7)},
        "cap90": (90, 7, 0, False, False),
        "cap100": (100, 7, 0, False, False),
        "reverse": (95, 7, 0, False, True),
        "deals": (95, 7, 0, True, False),
    }
    sums = {k: Counter() for k in spec}
    shops = defaultdict(Counter)
    context = Counter()
    for row in block["pairs"]:
        cache = {}
        for k, (pct, period, phase, offers, swap) in spec.items():
            if (offers, swap) not in cache:
                reference, points = amounts(row, deals=offers, swap=swap)
                cache[(offers, swap)] = reference, sequences(points)
            reference, runs = cache[(offers, swap)]
            cap = reference * pct // 100
            result = measure(runs, cap, period, phase)
            sums[k].update(result)
            if k == "every7":
                shops[row[0]].update(result)
        cap = row[1] * 95 // 100
        for d in row[3]:
            if d is None:
                continue
            a, b, t, u = d
            if t is not None and u == 0:
                context["eligiblePairDays"] += 1
                if t:
                    context["fixedDealDays"] += 1
                    context["crossesBudget"] += t + b <= cap < 2 * a + b
    phases = Counter()
    for name, ctr in sums.items():
        if name == "every7" or name.startswith("phase"):
            phases.update(ctr)
    sums["allPhases"] = phases
    need(
        sums["every1"]["opportunities"]
        == sums["every1"]["plain"]
        == sums["every1"]["history"]
    )
    return {
        "metadata": block["meta"],
        "cases": {k: finish(v) for k, v in sums.items()},
        "byShop": {k: finish(v) for k, v in shops.items()},
        "offerDays": dict(context),
    }


def total(groups):
    counter = Counter()
    for g in groups:
        counter.update({k: v for k, v in g.items() if type(v) is int})
    return finish(counter)


def report(data):
    years = {str(d["meta"]["year"]): series(d) for d in data["cohorts"]}
    pooled = {
        k: total([y["cases"][k] for y in years.values()])
        for k in years["2026"]["cases"]
    }
    return {"source": src.SOURCE, "url": src.SITE, "year": years, "all": pooled}


def show(data):
    for k, y in data["year"].items():
        print(k, y["cases"]["every7"], y["offerDays"])
    print("pooled", data["all"]["every7"])


if __name__ == "__main__":
    data = report(src.load())
    raw = src.encode(data)
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as handle:
            handle.write(raw)
    need(OUT.read_bytes() == raw)
    show(data)
