"""Bounded PriceCatcher response replay. Aggregate-only offline check or --raw."""

import json
import sys
from array import array
from bisect import bisect_right
from collections import Counter, defaultdict
from hashlib import sha256

from . import catch_renew_watchtray_long as source

need = source.need
ROOT = source.prior.ROOT
OUT = ROOT / "results/catch-renew-dropboard-budget.json"
PLAN = ROOT / "research/catch-renew-dropboard-budget-plan.ko.md"
EXT = PLAN.with_name("catch-renew-dropboard-budget-extension.ko.md")
PIN = "f4bd671b560807964ca07d8790b088d79ca7e44cf883725098dda72711c956c1"
RATES = (32, 64, 128)
SIZES = (1, 10, 100)
PCTS = (90, 98)
STEPS = (3, 7, 14)
PUBLIC = ("current", "packedCurrent", "fall", "packedFall")
ARMS = (
    *PUBLIC,
    "publicChange",
    "privateChange",
    "forgot",
    "change",
    "direct",
    *(f"history{k}" for k in STEPS),
)
CREDIT = "KPDN and DOSM Malaysia, PriceCatcher, CC BY 4.0. Modified into aggregate simulated traffic and price opportunities. Research only."


def august():
    bank = source.SOURCE.read_bytes()
    need(sha256(bank).hexdigest() == source.OLD)
    entries = json.loads(bank)["data"]["2025Q3"]["meta"]["sources"]
    meta = next(x for x in entries if x["file"] == "pricecatcher_2025-08.csv")
    path = ROOT / "artifacts/prices-grocery" / meta["file"]
    need(sha256(path.read_bytes()).hexdigest() == meta["sha256"])
    products = {}
    memo = {}
    rows = [0] * 31
    used = [0] * 28
    with path.open("rb") as f:
        need(next(f).strip() == b"date,premise_code,item_code,price")
        for line in f:
            day, a, b, c = line.strip().split(b",")
            need(day.startswith(b"2025-08-"))
            i = int(day[-2:]) - 1
            rows[i] += 1
            key = int(a), int(b)
            if i >= 28 or min(key) <= 0:
                continue
            if c not in memo:
                memo[c] = source.prior.my.sen(c)
            if key not in products:
                products[key] = array("i", [0]) * 28
            need(not source.prior.my.update(products[key], i, memo[c]))
            used[i] += 1
    need(sum(rows) == meta["rows"])
    return products, {
        "rows": rows,
        "used": used,
        "items": len(products),
        "source": meta,
    }


def width(x):
    """Number of bytes for an unsigned LEB128 field."""
    return max(1, (x.bit_length() + 6) // 7)


def pages(products, days, falls=None):
    """Price schedules for the whole seller, independent of the selected watches."""
    costs = {k: [32] * days for k in PUBLIC}
    costs["publicChange"] = [32] * days
    change_last = [0] * days
    last = [0] * days
    fall_last = [0] * days
    for sku, path in products:
        need(0 < sku < 2**32)
        prev = 0
        for d, p in enumerate(path):
            if p != prev:
                costs["publicChange"][d] += width(sku - change_last[d]) + width(p)
                change_last[d] = sku
            if p > 0:
                need(p < 2**32)
                costs["current"][d] += 8
                costs["packedCurrent"][d] += width(sku - last[d]) + width(p)
                last[d] = sku
                if prev > p:
                    if falls is not None:
                        falls.setdefault(sku, []).append((d, p, prev - p))
                    costs["fall"][d] += 12
                    costs["packedFall"][d] += (
                        width(sku - fall_last[d]) + width(p) + width(prev - p)
                    )
                    fall_last[d] = sku
            prev = p
    return costs


def match(falls, selected, limits, start):
    """Read the seller's item, day, amount and delta, then look up a fresh quote."""
    candidates = [0] * len(selected[0][1])
    for (sku, path), limit in zip(selected, limits, strict=True):
        for day, amount, drop in falls.get(sku, ()):
            if day > start and 0 < amount <= limit < amount + drop:
                # A mismatch would invalidate the same-day price model.
                need(path[day] == amount)
                candidates[day] += 1
    return candidates


def peaks(path, t):
    """13 days preceding t, newest-first skyline. Day of a gap ends the evidence."""
    if path[t] <= 0:
        return []
    out = []
    high = path[t]
    for i in range(t - 1, max(-1, t - 14), -1):
        p = path[i]
        if p <= 0:
            out.append((i, 0))
            break
        if p > high:
            out.append((i, p))
            high = p
    return out


def entered(price, cap, records, old, last):
    if not 0 < price <= cap:
        return False
    for t, p in records:
        if t <= last:
            break
        if p == 0:
            return False
        if p > cap:
            return True
    return old > cap


def history(paths, limits, start, step, shop):
    last = start
    for t in range(start + 1 + shop % step, len(paths[0]), step):
        bill = 32 + 9 * len(paths)
        hit = onset = 0
        for path, cap in zip(paths, limits, strict=True):
            records = peaks(path, t)
            bill += 5 * len(records)
            if entered(path[t], cap, records, path[last], last):
                hit += 1
                onset += path[t - 1] > cap
        yield bill, hit, onset, 0, 0, 0
        last = t


def signals(paths, limits, start):
    days = len(paths[0])
    onset, repeat, unknown = ([0] * days for _ in range(3))
    gaps = 0
    for row, cap in zip(paths, limits, strict=True):
        active = False
        for t in range(start + 1, days):
            p = row[t]
            if not 0 < p <= cap:
                gaps += p <= 0
                active = False
            elif row[t - 1] > cap:
                onset[t] += 1
                active = True
            elif row[t - 1] != p:
                if active:
                    repeat[t] += 1
                else:
                    unknown[t] += 1
    return onset, repeat, unknown, gaps


def private(paths, start):
    costs = [32] * len(paths[0])
    for t in range(start + 1, len(costs)):
        full = change = 0
        for row in paths:
            size = width(row[t])
            full += size
            if row[t] != row[t - 1]:
                change += 1 + size
        costs[t] += min(full, change)
    return costs


def reads(method, page, signals, start, n):
    onset, repeat, unknown, _ = signals
    for d in range(start + 1, len(onset)):
        true = onset[d]
        if method in ("direct", "privateChange"):
            yield (32 + 12 * n if method == "direct" else page[d]), true, true, 0, 0, 0
            continue
        if method == "forgot" and (d - start) % 7 == 0:
            true = 0
        yield page[d], 0, 0, 0, 0, 0
        dupe = repeat[d] if method == "change" else 0
        other = unknown[d] if method == "change" else 0
        quotes = true + dupe + other
        if quotes:
            # All quotes are refreshed against the same daily price tape.
            yield 32 + 12 * quotes, true, true, dupe, other, quotes


def meter(enrol, transactions, days, books):
    """Stop at the first overflow. Later transactions belong to the shadow only."""
    spent = [enrol]
    tally = [(0, 0, 0, 0, 0, 0)]
    hits = starts = dup = bad = conf = checks = 0
    for bill, h, s, d, b, q in transactions:
        hits += h
        starts += s
        dup += d
        bad += b
        conf += q
        checks += bool(q)
        spent.append(spent[-1] + bill)
        tally.append((hits, starts, dup, bad, conf, checks))
    for rate, book in zip(RATES, books, strict=True):
        limit = days * rate
        need(enrol <= limit)
        pos = bisect_right(spent, limit) - 1
        h, s, d, b, q, k = tally[pos]
        exhausted = int(pos + 1 < len(spent))
        book.update(
            {
                "bytes": min(spent[-1], limit),
                "calls": pos + 1 + int(exhausted and spent[pos] < limit),
                "partialBytes": (limit - spent[pos]) * exhausted,
                "exhausted": exhausted,
                "confirmed": q,
                "confirmCalls": k,
                "hit": h,
                "onset": s,
                "duplicate": d,
                "unsupported": b,
                "shopsHit": int(bool(h)),
                "shopsOnset": int(bool(s)),
                "lostBudget": hits - h,
                "lostBudgetOnset": starts - s,
                "fullBytes": spent[-1],
                "fullCalls": len(spent),
            }
        )


def setup():
    return {
        str(n): {
            str(p): {
                "base": Counter(),
                "arms": {a: [Counter() for _ in RATES] for a in ARMS},
            }
            for p in PCTS
        }
        for n in (*SIZES, "exact100")
    }


def replay(data, days):
    grouped = defaultdict(list)
    for (shop, sku), path in data.items():
        grouped[shop].append((sku, path))
    result = setup()
    for number, (shop, products) in enumerate(grouped.items(), 1):
        products.sort()
        start = next(t for t in range(days) if any(p[t] > 0 for _, p in products))
        falls = {}
        catalog = pages(products, days, falls)
        known = [(sku, p) for sku, p in products if p[start] > 0]
        for n in SIZES:
            selected = known[:n]
            paths = [p for _, p in selected]
            size = len(paths)
            enrol = 32 + 8 * size
            catalog["privateChange"] = private(paths, start)
            for pct in PCTS:
                target = result[str(n)][str(pct)]
                if size == 100:
                    target = setup()["exact100"][str(pct)]
                limits = [path[start] * pct // 100 for path in paths]
                marks = signals(paths, limits, start)
                observed = match(falls, selected, limits, start)
                need(marks[0] == observed)
                count = sum(marks[0])
                target["base"].update(
                    {
                        "shops": 1,
                        "full": int(size == n),
                        "watches": size,
                        "days": size * (days - start - 1),
                        "gap": marks[-1],
                        "enrol": enrol,
                        "target": count,
                        "eligible": int(count > 0),
                    }
                )
                for arm, books in target["arms"].items():
                    if arm.startswith("history"):
                        events = history(paths, limits, start, int(arm[7:]), shop)
                    else:
                        page = catalog.get(arm, catalog["packedCurrent"])
                        inputs = (
                            (observed, *marks[1:])
                            if arm in ("fall", "packedFall")
                            else marks
                        )
                        events = reads(arm, page, inputs, start, size)
                    meter(enrol, events, days, books)
                if size == 100:
                    for key in ("100", "exact100"):
                        combined = result[key][str(pct)]
                        combined["base"].update(target["base"])
                        for name, totals in combined["arms"].items():
                            for total, added in zip(
                                totals, target["arms"][name], strict=True
                            ):
                                total.update(added)
        if number % 1000 == 0:
            print(days, number, file=sys.stderr, flush=True)
    return result


def capture():
    data, audit = source.read()
    need(audit == source.frozen()["audit"])
    may = replay(data, 84)
    del data
    data, audit = august()
    return {
        "base": source.PIN,
        "plan": sha256(PLAN.read_bytes()).hexdigest(),
        "credit": CREDIT,
        "rates": list(RATES),
        "extension": sha256(EXT.read_bytes()).hexdigest(),
        "aug": audit,
        "results": {"84": may, "28": replay(data, 28)},
    }


def verify(data):
    need(data["credit"] == CREDIT and data["base"] == source.PIN)
    need(sha256(source.SOURCE.read_bytes()).hexdigest() == source.OLD)
    need(
        data["aug"]["source"]
        in json.loads(source.SOURCE.read_bytes())["data"]["2025Q3"]["meta"]["sources"]
    )
    need(data["plan"] == sha256(PLAN.read_bytes()).hexdigest())
    need(data["rates"] == list(RATES))
    need(data["extension"] == sha256(EXT.read_bytes()).hexdigest())
    audit = data["aug"]
    need(sum(audit["rows"]) == audit["source"]["rows"])
    need(audit["used"] == audit["rows"][:28])
    need(set(data["results"]) == {"84", "28"})
    for duration, groups in data["results"].items():
        days = int(duration)
        need(set(groups) == set(map(str, SIZES)) | {"exact100"})
        for size, scenarios in groups.items():
            need(set(scenarios) == set(map(str, PCTS)))
            for pct, case in scenarios.items():
                z = case["base"]
                if size == "exact100":
                    need(z["shops"] == groups["100"][pct]["base"]["full"])
                    need(z["watches"] == 100 * z["shops"])
                else:
                    need(z["shops"] <= z["watches"] <= int(size) * z["shops"])
                need(0 <= z["gap"] <= z["days"] <= z["watches"] * (days - 1))
                need(z["enrol"] == 32 * z["shops"] + 8 * z["watches"])
                need(z["eligible"] <= min(z["shops"], z["target"]))
                arms = case["arms"]
                need(set(arms) == set(ARMS))
                for method, records in arms.items():
                    prev = None
                    for rate, r in zip(RATES, records, strict=True):
                        need(all(type(v) is int and v >= 0 for v in r.values()))
                        need(
                            z["enrol"]
                            <= r["bytes"]
                            <= min(r["fullBytes"], z["shops"] * days * rate)
                        )
                        need(z["shops"] <= r["calls"] <= r["fullCalls"])
                        need(r["exhausted"] <= z["shops"])
                        need(r["shopsOnset"] <= min(r["onset"], r["shopsHit"]))
                        need(r["shopsHit"] <= min(r["hit"], z["eligible"]))
                        need(r["onset"] <= r["hit"] <= z["target"])
                        total = r["hit"] + r["lostBudget"]
                        fast = r["onset"] + r["lostBudgetOnset"]
                        need(fast <= total <= z["target"])
                        if not method.startswith("history"):
                            need(fast == total and r["onset"] == r["hit"])
                            if method != "forgot":
                                need(total == z["target"])
                        if method != "change":
                            need(r["duplicate"] == r["unsupported"] == 0)
                        if method in ("direct", "privateChange") or method.startswith(
                            "history"
                        ):
                            need(r["confirmed"] == r["confirmCalls"] == 0)
                        else:
                            need(
                                r["confirmed"]
                                == r["hit"] + r["duplicate"] + r["unsupported"]
                            )
                            need(r["confirmCalls"] <= r["confirmed"])
                        if prev:
                            for field in (
                                "bytes",
                                "calls",
                                "hit",
                                "onset",
                                "shopsHit",
                                "shopsOnset",
                            ):
                                need(prev[field] <= r[field])
                            need(prev["exhausted"] >= r["exhausted"])
                            need(
                                prev["fullBytes"] == r["fullBytes"]
                                and prev["fullCalls"] == r["fullCalls"]
                            )
                            need(total == prev["hit"] + prev["lostBudget"])
                            need(fast == prev["onset"] + prev["lostBudgetOnset"])
                        prev = r
                for a, b in (("fall", "packedFall"), ("current", "packedCurrent")):
                    for x, y in zip(arms[a], arms[b], strict=True):
                        need(x["fullBytes"] >= y["fullBytes"] and x["hit"] <= y["hit"])
    return data


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return verify(json.loads(raw))


def main():
    need(sys.argv[1:] in ([], ["--raw"]))
    data = frozen()
    if sys.argv[1:]:
        need(capture() == data)
    print("days watch_max cap_pct targets arm hits_at_32_64_128 onset_at_32_64_128")
    for days, sizes in data["results"].items():
        for n, cases in sizes.items():
            for pct, case in cases.items():
                for arm, records in case["arms"].items():
                    print(
                        days,
                        n,
                        pct,
                        case["base"]["target"],
                        arm,
                        *(r["hit"] for r in records),
                        *(r["onset"] for r in records),
                    )


if __name__ == "__main__":
    main()
