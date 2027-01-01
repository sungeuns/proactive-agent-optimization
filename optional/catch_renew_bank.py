"""Use past unused inspection capacity on a later public price crossing."""

import argparse
import json
from array import array
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from .catch_renew_crossing_cost import CACHE, ROOT, cents, digest
from .catch_renew_doorbell_price import PIN as PRIOR_PIN
from .catch_renew_doorbell_price import RESULT as PRIOR
from .catch_renew_doorbell_price import wire

PLAN = ROOT / "research/catch-renew-bank-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-bank.json"
PLAN_HASH = "9386f3a29349a5c93f9eb9ae96c1f14897f1874d8204139d989264a81ed14820"
PIN = "a0be667aadc9c52d48bce5d9f4c92873e9f20470d3949427644a36ca33ff29c6"
QUARTERS = [(2024 + n // 4, 1 + n % 4) for n in range(2, 11)]
# capacity, last partial block enabled, inspection rule, signal detail
MODES = {
    "weekly": (1, False, "weekly", "pair"),
    "expire": (1, False, "quiet", "pair"),
    "save": (2, False, "quiet", "pair"),
    "last": (1, True, "quiet", "pair"),
    "two": (2, True, "quiet", "pair"),
    "three": (3, True, "quiet", "pair"),
    "four": (4, True, "quiet", "pair"),
    "all": (100, True, "quiet", "pair"),
    "prepaid": (100, True, "prepaid", "pair"),
    "repair": (2, True, "repair", "pair"),
    "current": (2, True, "quiet", "current"),
    "plain": (2, True, "quiet", "plain"),
}
SCENES = {"now": (0, False), "late": (1, False), "burst": (0, True), "both": (1, True)}
FIELDS = (
    "hit",
    "checks",
    "fallback",
    "tail",
    "same",
    "exact",
    "extra",
    "lost",
    "peak",
    "multiple",
    "days_max",
    "gain_fixed",
    "loss_fixed",
)


def need(ok):
    if not ok:
        raise ValueError("inconsistent bank replay")


def read(cache, year, quarter):
    m = quarter * 3 - 2
    start = date(year, m, 1)
    days = (date(year + (quarter == 4), m + 3 if quarter < 4 else 1, 1) - start).days
    dates = [start + timedelta(days=i) for i in range(days)]
    indexes = {d.isoformat().encode(): i for i, d in enumerate(dates)}
    meta = []
    panel, excluded, memo = {}, set(), {}
    daily = [0] * days
    for month in range(m, m + 3):
        path = cache / f"pricecatcher_{year}-{month:02d}.csv"
        rows = dupe = bad = zero = 0
        with path.open("rb") as f:
            need(next(f).strip() == b"date,premise_code,item_code,price")
            for line in f:
                d, p, i, s = line.rstrip().split(b",")
                t = indexes[d]
                need(dates[t].month == month and p.isdigit() and i.isdigit())
                if s not in memo:
                    memo[s] = cents(s)
                price = memo[s]
                key = (int(p), int(i))
                if key not in panel:
                    panel[key] = array("i", [-1]) * days
                prior = panel[key][t]
                if prior >= 0:
                    if prior == price:
                        dupe += 1
                    else:
                        bad += 1
                        excluded.add(key)
                panel[key][t] = price
                daily[t] += 1
                rows += 1
                zero += int(price == 0)
        meta.append(
            {
                "file": path.name,
                "sha256": digest(path),
                "rows": rows,
                "duplicates": dupe,
                "conflicts": bad,
                "zero": zero,
            }
        )
    for k in excluded:
        del panel[k]
    return (
        panel,
        [int(d.strftime("%Y%m%d")) for d in dates],
        {"days": days, "excluded": len(excluded), "pairs": len(panel), "sources": meta},
        daily,
    )


def trace(a, before, cap):
    truth = []
    event = 0
    drops = []
    for d, value in enumerate(a):
        if value <= 0:
            truth.append(0)
            continue
        if value < before:
            if before > cap >= value:
                event += 1
            drops.append((d, before, value))
        truth.append(1 << (event - 1) if event and value <= cap else 0)
        before = value
    return truth, drops, event


def signals(drops, cap, phase, lag, burst):
    out = {"plain": [], "current": [], "pair": []}
    for t, prev, price in drops:
        if burst and (phase + t) % 15 < 3:
            continue
        pair = (t + lag, t)
        out["plain"].append(pair)
        if price <= cap:
            out["current"].append(pair)
            if prev > cap:
                out["pair"].append(pair)
    return out


def visits(n, events, limit, tail, rule):
    # All grants are determined by the agreed period, independently of future prices.
    blocks = n // 7
    end = n if tail else blocks * 7
    balance = blocks if rule == "prepaid" else 0
    paid = []
    j = 0
    for start in range(0, end, 7):
        if start + 7 <= end and rule != "prepaid":
            balance = min(limit, balance + 1)
        stop = min(start + 7, end)
        before = len(paid)
        while j < len(events) and events[j][0] < stop:
            if balance:
                paid.append(events[j])
                balance -= 1
            j += 1
        if (
            stop == start + 7
            and before == len(paid)
            and (rule == "weekly" or rule == "repair" and balance > 1)
        ):
            paid.append((stop - 1, None))
            balance -= 1
        need(balance >= 0 and len(paid) <= blocks)
    return paid


def evaluate(w, truth, paid):
    hit = same = exact = tail = regular = 0
    peak = repeat = k = 0
    last = -1
    for day, sent in paid:
        episode = truth[day]
        hit |= episode
        if sent is None:
            regular += 1
        elif truth[sent] == episode:
            same |= episode
            if w[sent] == w[day]:
                exact |= episode
        if day >= len(w) // 7 * 7:
            tail |= episode
        block = day // 7
        k = k + 1 if block == last else 1
        last = block
        peak = max(peak, k)
        repeat += int(k == 2)
    return hit, regular, tail, same, exact, peak, repeat


def replay(panel, dates):
    days = len(dates)
    counts = Counter(
        {
            k: 0
            for k in (
                "watches",
                "episodes",
                "grants",
                "fixed",
                "drops",
                "tail_episodes",
                "no_grants",
                "no_grant_episodes",
            )
        }
    )
    fixed_load = [0] * days
    costs = {k: [0, 0] for k in ("plain", "current", "pair")}
    rows = {tag: {name: [0] * len(FIELDS) for name in MODES} for tag in SCENES}
    loads = {tag: {name: [0] * days for name in MODES} for tag in SCENES}
    for key, prices in panel.items():
        start = next((i for i, x in enumerate(prices) if x > 0), None)
        if start is None:
            continue
        cap = prices[start] * 95 // 100
        mark = next(
            (i for i in range(start + 7, days, 7) if 0 < prices[i] <= cap), None
        )
        if mark is None:
            continue
        offset = mark + 1
        a = prices[offset:]
        n = len(a)
        end = n // 7 * 7
        truth, drops, total = trace(a, prices[mark], cap)
        counts["watches"] += 1
        counts["episodes"] += total
        counts["tail_episodes"] += sum(t >= end and p > cap >= v for t, p, v in drops)
        counts["grants"] += end // 7
        if end == 0:
            counts["no_grants"] += 1
            counts["no_grant_episodes"] += total
        fixed = 0
        for t in range(6, end, 7):
            fixed_load[t + offset] += 1
            fixed |= truth[t]
        counts["fixed"] += fixed.bit_count()
        counts["drops"] += len(drops)
        for t, prev, price in drops:
            for mode, fields in (
                ("plain", ()),
                ("current", (price,)),
                ("pair", (prev, price)),
            ):
                costs[mode][int(t >= end)] += wire(*key, dates[t + offset], *fields)
        if not end:
            continue
        phase = key[0] * 131 + key[1] + offset
        for tag, (lag, burst) in SCENES.items():
            offers = signals(drops, cap, phase, lag, burst)
            for name, (limit, tail, rule, format_) in MODES.items():
                events = offers[format_]
                if not events and rule == "quiet":
                    paid = []
                else:
                    paid = visits(n, events, limit, tail, rule)
                hit, fallback, late, same, exact, peak, multi = evaluate(a, truth, paid)
                if name == "weekly":
                    base = hit
                row = rows[tag][name]
                row[0] += hit.bit_count()
                row[1] += len(paid)
                row[2] += fallback
                row[3] += late.bit_count()
                row[4] += same.bit_count()
                row[5] += exact.bit_count()
                row[6] += (hit & ~base).bit_count()
                row[7] += (base & ~hit).bit_count()
                row[8] = max(row[8], peak)
                row[9] += multi
                row[11] += (hit & ~fixed).bit_count()
                row[12] += (fixed & ~hit).bit_count()
                load = loads[tag][name]
                for i, _ in paid:
                    load[offset + i] += 1
    for tag, arm in rows.items():
        for name, row in arm.items():
            row[10] = max(loads[tag][name])
    return {
        "counts": dict(counts),
        "costs": costs,
        "fixed_daily": fixed_load,
        "results": {
            tag: {
                name: dict(zip(FIELDS, row, strict=True)) for name, row in arm.items()
            }
            for tag, arm in rows.items()
        },
        "loads": loads,
    }


def quarter(cache, year, q):
    panel, dates, meta, daily = read(cache, year, q)
    return dict(meta=meta, daily=daily, **replay(panel, dates))


def audit(doc):
    need(doc["plan"] == PLAN_HASH == digest(PLAN))
    need(digest(PRIOR) == PRIOR_PIN)
    prior = json.loads(PRIOR.read_bytes())["q3"]
    data = doc["data"]
    need(set(data) == {f"{y}Q{q}" for y, q in QUARTERS})
    for label, part in data.items():
        c = part["counts"]
        m = part["meta"]
        need(len(part["daily"]) == m["days"] == len(part["fixed_daily"]))
        need(sum(part["daily"]) == sum(s["rows"] for s in m["sources"]))
        need(sum(part["fixed_daily"]) == c["grants"])
        need(set(part["results"]) == set(SCENES) == set(part["loads"]))
        for tag, arms in part["results"].items():
            need(set(arms) == set(MODES) == set(part["loads"][tag]))
            weekly = arms["weekly"]["hit"]
            need(arms["weekly"]["checks"] == c["grants"])
            for name, r in arms.items():
                need(
                    set(r) == set(FIELDS)
                    and all(type(x) is int and x >= 0 for x in r.values())
                )
                load = part["loads"][tag][name]
                need(
                    len(load) == m["days"]
                    and sum(load) == r["checks"]
                    and max(load) == r["days_max"]
                )
                need(all(type(x) is int and x >= 0 for x in load))
                need(
                    r["hit"]
                    == weekly + r["extra"] - r["lost"]
                    == c["fixed"] + r["gain_fixed"] - r["loss_fixed"]
                )
                need(
                    r["exact"]
                    <= r["same"]
                    <= r["hit"]
                    <= min(c["episodes"], r["checks"])
                    <= c["grants"]
                )
                need(r["checks"] <= c["grants"] and r["peak"] <= min(7, MODES[name][0]))
                need(r["tail"] <= r["hit"] and (MODES[name][1] or not r["tail"]))
                if MODES[name][2] != "weekly" and MODES[name][2] != "repair":
                    need(not r["fallback"])
            if tag == "now":
                order = ["expire", "save", "two", "three", "four", "all", "prepaid"]
                need(
                    [arms[k]["hit"] for k in order]
                    == sorted(arms[k]["hit"] for k in order)
                )
                # The weekly fallback can catch a previous week's still-active
                # discount after both original signals spent the same slot.
                need(arms["expire"]["hit"] <= weekly and not arms["expire"]["extra"])
                for k in order:
                    need(arms[k]["checks"] == arms[k]["exact"] == arms[k]["hit"])
        if label == "2024Q3":
            need(m == prior["meta"] and c["episodes"] == prior["counts"]["later"])
            need(
                c["fixed"] == prior["counts"]["fixed"]
                and c["grants"] == prior["counts"]["blocks"]
            )
            need(part["costs"]["pair"][0] == prior["results"]["ok"]["pair"]["bytes"])
            for s, old in zip(
                SCENES, ("ok", "late", "burst_0", "slowburst_0"), strict=True
            ):
                need(
                    part["results"][s]["weekly"]["hit"]
                    == prior["results"][old]["pair"]["hit"]
                )
    return doc


def verified():
    need(digest(OUT) == PIN)
    return audit(json.loads(OUT.read_bytes()))


def main():
    arg = argparse.ArgumentParser()
    arg.add_argument("--replay", action="store_true")
    arg.add_argument("--cache", type=Path, default=CACHE)
    args = arg.parse_args()
    doc = verified()
    for y, q in QUARTERS:
        key = f"{y}Q{q}"
        p = doc["data"][key]
        if args.replay:
            need(quarter(args.cache, y, q) == p)
        print(
            key,
            p["counts"]["episodes"],
            p["counts"]["fixed"],
            *[
                p["results"]["now"][s]["hit"]
                for s in ("weekly", "save", "two", "all", "prepaid")
            ],
            flush=True,
        )


if __name__ == "__main__":
    main()
