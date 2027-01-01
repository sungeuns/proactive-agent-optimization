"""DailyWatch. Rebuild 2+1 shopping baskets and replay all scheduled visit phases."""

import json
import sys
from array import array
from calendar import monthrange
from hashlib import sha256
from pathlib import Path
from statistics import median_low

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/catch-renew-dailywatch-malaysia-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-dailywatch-malaysia.json"
PLAN_SHA = "7df698c9bf50fbcb015b56b89c58f89163a39681b3369b880253b574f9a144d9"
PIN = "858e403dd2453e91d078cf1ad5f87bb6e68a8988329812f82938d5704fdf14b9"
YEARS = (2024, 2025, 2026)
TARGETS = (95, 90, 100)
PERIODS = (1, 3, 7, 14, 28)
WINDOW = 16
URL = "https://storage.data.gov.my/pricecatcher/pricecatcher_"
FIELDS = (
    "eligible",
    "endpoint",
    "history16",
    "full",
    "missEnded",
    "missCensored",
    "missOneDay",
)


def check(ok):
    if not ok:
        raise ValueError("DailyWatch source or calculation mismatch")


def digest(raw):
    return sha256(raw).hexdigest()


def sen(raw):
    whole, dot, rest = raw.partition(b".")
    check(whole.isdigit() and (not dot or rest.isdigit()) and not rest[2:].strip(b"0"))
    return 100 * int(whole) + int(rest[:2].ljust(2, b"0"))


def update(line, index, price):
    """0 is missing, -1 disqualifies just this day regardless of later duplicates."""
    old = line[index]
    line[index] = price if price > 0 and old in (0, price) else -1
    return old != 0


def scan(folder, year, month, panel):
    train = month == 9
    ym = f"{year}-{month:02}"
    path = folder / f"pricecatcher_{ym}.csv"
    check(0 < path.stat().st_size <= 80 * 1024 * 1024)
    days = {
        f"{ym}-{i + 1:02}".encode(): i + (31 if month == 11 else 0)
        for i in range(monthrange(year, month)[1])
    }
    memo = {}
    h = sha256()
    keys = count = used = duplicates = 0
    with path.open("rb") as f:
        header = f.readline()
        h.update(header)
        check(header.strip() == b"date,premise_code,item_code,price")
        for raw in f:
            count += 1
            check(count <= 3500000 and len(raw) <= 256)
            h.update(raw)
            day, place, item, quote = raw.rstrip().split(b",")
            index = days[day]
            store, sku = int(place), int(item)
            if store <= 0 or sku <= 0:
                continue
            if train:
                shop = panel.setdefault(store, {})
                if sku not in shop:
                    keys += 1
                    check(keys <= 500000)
                    shop[sku] = array("i", [0]) * 30
            else:
                shop = panel.get(store)
                if not shop or sku not in shop:
                    continue
            used += 1
            if quote not in memo:
                check(len(memo) < 100000)
                memo[quote] = sen(quote)
            duplicates += update(shop[sku], index, memo[quote])
    return {
        "url": URL + ym + ".csv",
        "sha256": h.hexdigest(),
        "rows": count,
        "used": used,
        "duplicateKeyDaysAfterFirst": duplicates,
    }


def select(year, shop, products):
    candidates = [
        code for code, path in products.items() if sum(p > 0 for p in path) >= 24
    ]
    candidates.sort(key=lambda code: (digest(f"{year}/{shop}/{code}".encode()), code))
    return tuple(candidates[:2]) if len(candidates) > 1 else ()


def totals(items, pair):
    a, b = pair
    return [
        2 * x + y if x > 0 and y > 0 else 0
        for x, y in zip(items[a], items[b], strict=True)
    ]


def extract(folder, year):
    train = {}
    source = [scan(folder, year, 9, train)]
    base = {}
    later = {}
    for shop, items in train.items():
        pair = select(year, shop, items)
        if not pair:
            continue
        base[shop] = totals(items, pair)
        later[shop] = {item: array("i", [0]) * 61 for item in pair}
    stores = len(train)
    del train
    for month in (10, 11):
        source.append(scan(folder, year, month, later))
    paths = sorted(
        ",".join(map(str, base[k] + totals(items, tuple(items))))
        for k, items in later.items()
    )
    return {"source": source, "septemberStores": stores, "dailySen": paths}


def segments(train, days, pct):
    """Generate above→within spells on observed dates and a gap-free prefix."""
    pre = [x for x in train if x]
    check(len(pre) > 0 and len(days) > 0)
    cap = median_low(pre) * pct // 100
    anchor = pre[-1]
    high = None
    low_before = False
    active = []
    repeat = False
    anchor_day = max(i for i, x in enumerate(train) if x) - len(train)
    series = train[anchor_day:] + days
    changes = []
    index = 0
    prior = None
    spells = []
    for offset, value in enumerate(series):
        day = offset + anchor_day
        index += value != prior
        prior = value
        if day >= 0:
            changes.append(index)
        if not value:
            continue
        if value > cap:
            if active:
                spells.append((high, active, repeat, day))
                active = []
            high = day
        else:
            if high is not None:
                if not active:
                    repeat = low_before
                active.append(day)
            low_before = True
    if active:
        spells.append((high, active, repeat, None))
    return cap, anchor, changes, spells


def visit(days, cap, anchor, p):
    last = [anchor] * p
    previous = []
    for i, value in enumerate(days):
        previous.append(last[i % p] > cap)
        if value:
            last[i % p] = value
    return previous


def empty():
    return dict.fromkeys(FIELDS, 0)


def score(count, period, history, previous, high, lows, end, phase=None):
    """The first actual observed visit in each phase can score this spell once."""
    weight = period if phase is None else 1
    count["eligible"] += weight
    visited = set()
    for day in lows:
        slot = day % period
        if slot in visited or (phase is not None and slot != phase):
            continue
        visited.add(slot)
        basic = previous[day]
        count["endpoint"] += basic
        count["history16"] += basic or high < 0 or history[day] - history[high] < WINDOW
        count["full"] += 1
    miss = weight - len(visited)
    count["missCensored" if end is None else "missEnded"] += miss
    if end == high + 2 and lows[0] == high + 1:
        count["missOneDay"] += miss


def table():
    return {
        part: empty() for part in ("all", "repeat", "continuous", "continuousRepeat")
    }


def add(target, period, history, previous, spell, phase=None):
    high, lows, again, end = spell
    score(target["all"], period, history, previous, high, lows, end, phase)
    if again:
        score(target["repeat"], period, history, previous, high, lows, end, phase)
    if lows[0] != high + 1:
        return
    n = 1
    while n < len(lows) and lows[n] == high + 1 + n:
        n += 1
    prefix = lows[:n]
    score(target["continuous"], period, history, previous, high, prefix, end, phase)
    if again:
        score(
            target["continuousRepeat"],
            period,
            history,
            previous,
            high,
            prefix,
            end,
            phase,
        )


def replay(sources):
    out = {}
    totals_by_year = {}
    phases = [table() for _ in range(7)]
    for year, part in sources.items():
        paths = part["dailySen"]
        check(0 < len(paths) <= 15000 and paths == sorted(paths))
        by_year = {str(p): {str(i): table() for i in PERIODS} for p in TARGETS}
        days_seen = no_observation = 0
        for encoded in paths:
            path = [int(x) for x in encoded.split(",")]
            check(len(path) == 91 and min(path) >= 0)
            train, days = path[:30], path[30:]
            check(sum(v > 0 for v in train) >= 18)
            days_seen += sum(v > 0 for v in days)
            no_observation += not any(days)
            for pct in TARGETS:
                cap, anchor, changes, spells = segments(train, days, pct)
                if not spells:
                    continue
                for period in PERIODS:
                    previous = visit(days, cap, anchor, period)
                    for spell in spells:
                        add(
                            by_year[str(pct)][str(period)],
                            period,
                            changes,
                            previous,
                            spell,
                        )
                        if pct == 95 and period == 7:
                            for phase, target in enumerate(phases):
                                add(target, period, changes, previous, spell, phase)
        out[year] = by_year
        totals_by_year[year] = {
            "stores": len(paths),
            "daysBoth": days_seen,
            "daysMissing": 61 * len(paths) - days_seen,
            "noEvaluationQuote": no_observation,
        }
    pooled = {}
    for pct in map(str, TARGETS):
        pooled[pct] = {}
        for period in map(str, PERIODS):
            merged = table()
            for group, counts in merged.items():
                for key in FIELDS:
                    counts[key] = sum(y[pct][period][group][key] for y in out.values())
                    if (pct, period) == ("95", "7"):
                        check(counts[key] == sum(r[group][key] for r in phases))
                check(counts["endpoint"] <= counts["history16"] <= counts["full"])
                check(
                    counts["eligible"]
                    == counts["full"] + counts["missEnded"] + counts["missCensored"]
                )
                if period == "1":
                    check(counts["eligible"] == counts["endpoint"])
            pooled[pct][period] = merged
    return {
        "pooled": pooled,
        "byYear": out,
        "byPhase95Weekly": phases,
        "coverage": totals_by_year,
    }


def build(data):
    check(digest(PLAN.read_bytes()) == PLAN_SHA)
    code = Path(__file__).read_bytes()
    key = f'PIN = "{PIN}"'.encode()
    check(code.count(key) == 1)
    doc = {
        "plan": PLAN_SHA,
        "script": digest(code.replace(key, b'PIN = ""')),
        "attribution": {
            "name": "PriceCatcher, Ministry of Domestic Trade and Department of Statistics Malaysia",
            "url": "https://data.gov.my/data-catalogue/pricecatcher",
            "license": "https://creativecommons.org/licenses/by/4.0/",
            "changes": "2 units + 1 unit at the same premise, anonymized daily sen totals from Sep 1 to Nov 30; zero means unobserved or ambiguous. Simulated target and visit schedules.",
        },
        "input": data,
        "summary": replay(data),
    }
    return (json.dumps(doc, indent=2, sort_keys=True) + "\n").encode()


def main(argv):
    if argv and argv[0] in ("--emit", "--check-csv") and len(argv) == 2:
        folder = Path(argv[1])
        result = build({str(year): extract(folder, year) for year in YEARS})
        if argv[0] == "--emit":
            sys.stdout.buffer.write(result)
            return
    elif not argv:
        raw = OUT.read_bytes()
        check(digest(raw) == PIN)
        result = build(json.loads(raw)["input"])
    else:
        raise SystemExit("expected no arguments or --check-csv DIR / --emit DIR")
    check(digest(result) == PIN and OUT.read_bytes() == result)
    print("DailyWatch Malaysia OK")


if __name__ == "__main__":
    main(sys.argv[1:])
