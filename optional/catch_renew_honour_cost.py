"""Frozen daily public-price protection scenario, no customer or account data."""

import argparse
import hashlib
import json
from bisect import bisect_right
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path

from . import catch_renew_crossing_cost as corpus

PLAN = corpus.PLAN.with_name("catch-renew-honour-cost-plan.ko.md")
RESULT = corpus.RESULT.with_name("catch-renew-honour-cost.json")
PLAN_HASH = "f9cc84d6ff5569657627d9469b9311d535659a91081bf186542c19554807e7c3"
RESULT_HASH = "3ce10f8fe269ab6d24ca1a0ad0ac9586d603aeea6e8df600b1bccddb3b2a1ee5"
BASE = ("code", "random", "small", "large", "risk")
POLICIES = ("all", *BASE, *("half_" + name for name in BASE))
METRICS = (
    "selected",
    "saving",
    "next",
    "next_up",
    "next_cost",
    "known",
    "up",
    "cost",
    "last_up",
    "last_cost",
    "hidden",
    "over",
    "extra",
)
MONTHS = ("10", "11", "12")


def need(ok):
    if not ok:
        raise ValueError("Invalid price exposure record")


def feature(price, drop, rise):
    return f"{bisect_right([10, 50, 100, 200, 500], drop)}-{bisect_right([200, 500, 1000, 2000, 5000], price)}-{int(rise)}"


def known_at(prices, i):
    """Facts available by the offer date, including immediately previous calendar day."""
    today = prices[i]
    if not (prices[i - 1] > today > 0):
        return None
    drop = prices[i - 1] - today
    rise = any(prices[j] > prices[j - 1] > 0 for j in range(max(1, i - 7), i))
    return drop, feature(today, drop, rise)


def evaluate(prices, i):
    """One unit at any day's maximum posted price. Missing calendar days censor."""
    p = prices[i]
    a, b, c = prices[i + 1 : i + 4]
    cut = prices[i - 1] - p
    one = max(a - p, 0)
    known = min(a, b, c) > 0
    peak = max(a - p, b - p, c - p, 0) if known else 0
    end = max(c - p, 0) if known else 0
    return (
        1,
        cut,
        int(a > 0),
        int(one > 0),
        one,
        int(known),
        int(peak > 0),
        peak,
        int(end > 0),
        end,
        int(peak > 0 and end == 0),
        int(peak > cut),
        max(0, peak - cut),
    )


def market(products):
    days = defaultdict(dict)
    for sku, prices in products.items():
        for i in range(1, len(prices) - 3):
            x = known_at(prices, i)
            if x is not None:
                days[i][sku] = x
    return days


def train(panel):
    bins = defaultdict(lambda: [0, 0])
    n = 0
    for store in panel.values():
        for prices in store.values():
            for i in range(1, len(prices) - 3):
                offer = known_at(prices, i)
                if offer is not None:
                    n += 1
                    row = evaluate(prices, i)
                    bucket = bins[offer[1]]
                    bucket[0] += row[5]
                    bucket[1] += row[7]
    return {"offers": n, "bins": dict(bins)}


def model(bins):
    prior = Fraction(sum(v for _, v in bins.values()), sum(n for n, _ in bins.values()))
    return defaultdict(
        lambda: prior, {k: (v + prior * 20) / (n + 20) for k, (n, v) in bins.items()}
    )


def retain(ranked, drops):
    """Meet a floor on total potential savings, within the same count budget."""
    k = (len(ranked) + 1) // 2
    chosen = set(ranked[:k])
    savings = sum(drops[s] for s in chosen)
    total = sum(drops.values())
    if savings * 2 < total:
        key = lambda s: (drops[s], s)
        for old, new in zip(
            sorted(chosen, key=key),
            sorted(ranked[k:], key=key, reverse=True),
            strict=False,
        ):
            chosen.remove(old)
            chosen.add(new)
            savings += drops[new] - drops[old]
            if savings * 2 >= total:
                break
    need(len(chosen) == k and savings * 2 >= total)
    return sorted(chosen)


def select(shop, day, offers, means):
    drops = {s: v[0] for s, v in offers.items()}

    def shuffle(s):
        return hashlib.sha256(f"honour/{shop}/{day}/{s}".encode()).digest()

    rankings = {
        "code": sorted(offers),
        "random": sorted(offers, key=lambda s: (shuffle(s), s)),
        "small": sorted(offers, key=lambda s: (drops[s], s)),
        "large": sorted(offers, key=lambda s: (-drops[s], s)),
        "risk": sorted(offers, key=lambda s: (means[offers[s][1]], s)),
    }
    out = {"all": rankings["code"]}
    for name, ranked in rankings.items():
        out[name] = ranked[: (len(ranked) + 1) // 2]
        out["half_" + name] = retain(ranked, drops)
    return out


def allocate():
    return {p: [0] * len(METRICS) for p in POLICIES}


def study(panel, means):
    tables = [{m: allocate() for m in MONTHS} for _ in range(2)]
    groups = [Counter(), Counter()]
    odd = [Counter(), Counter()]
    curve = Counter()
    for shop, store in panel.items():
        for day, offers in market(store).items():
            month = MONTHS[(day >= 31) + (day >= 61)]
            choices = select(shop, day, offers, means)
            truths = {s: evaluate(store[s], day) for s in offers}
            complete = all(r[5] for r in truths.values())
            curve.update(r[7] for r in truths.values() if r[5])
            for subset in range(1 + complete):
                groups[subset][month] += 1
                odd[subset][month] += len(offers) % 2
                rows = tables[subset][month]
                for policy, items in choices.items():
                    acc = rows[policy]
                    for s in items:
                        for j, v in enumerate(truths[s]):
                            acc[j] += v
    return {
        "hist": [[v, n] for v, n in sorted(curve.items(), reverse=True)],
        **{
            name: {
                "shop_days": dict(groups[i]),
                "odd_shop_days": dict(odd[i]),
                "months": {
                    m: {p: dict(zip(METRICS, r, strict=True)) for p, r in t.items()}
                    for m, t in tables[i].items()
                },
            }
            for i, name in enumerate(("observed", "complete"))
        },
    }


def input_for(cache, year):
    panel, info = corpus.read(cache, year)
    need(
        info["excluded_pairs"] == 0
        and not any(r["conflicts"] or r["duplicates"] for r in info["sources"])
    )
    return panel, info


def replay(cache=corpus.CACHE):
    panel, info = input_for(cache, 2023)
    frozen = train(panel)
    means = model(frozen["bins"])
    out = {"2023": {"source": info, "fit": frozen}}
    del panel
    for y in (2024, 2025):
        panel, info = input_for(cache, y)
        out[str(y)] = {"source": info, **study(panel, means)}
        del panel
    return out


def totals(section):
    return {
        p: {m: sum(a[p][m] for a in section["months"].values()) for m in METRICS}
        for p in POLICIES
    }


def concentration(hist, percent):
    n = sum(n for _, n in hist)
    k = (n * percent + 99) // 100
    cost = 0
    left = k
    for premium, entries in hist:
        used = min(left, entries)
        cost += used * premium
        left -= used
        if left == 0:
            break
    return k, cost


def check_month(table, groups, complete):
    all_rows = table["all"]
    need(set(table) == set(POLICIES) and groups > 0)
    need(groups <= all_rows["selected"])
    expected = table["code"]["selected"]
    need(all_rows["selected"] <= 2 * expected <= all_rows["selected"] + groups)
    for name, d in table.items():
        need(set(d) == set(METRICS))
        need(all(type(x) is int and 0 <= x <= all_rows[k] for k, x in d.items()))
        n = d["selected"]
        need(n <= d["saving"] and (name == "all" or n == expected))
        need(d["known"] <= d["next"] <= n)
        need(0 <= d["next_up"] <= d["next"] and d["next_cost"] >= d["next_up"])
        need(0 <= d["over"] <= d["up"] <= d["known"] and d["cost"] >= d["up"])
        need(d["last_up"] + d["hidden"] == d["up"])
        need(d["last_up"] <= d["last_cost"] <= d["cost"])
        need(d["over"] <= d["extra"] <= d["cost"] - d["up"])
        need(d["cost"] - d["extra"] <= d["saving"])
        if complete:
            need(
                d["known"] == n
                and d["next_cost"] <= d["cost"]
                and d["next_up"] <= d["up"]
            )
        if name.startswith("half_"):
            need(2 * d["saving"] >= all_rows["saving"])
            need(d["saving"] >= table[name[5:]]["saving"])
        if name != "all":
            need(table["small"]["saving"] <= d["saving"] <= table["large"]["saving"])
    need(table["large"] == table["half_large"])


def validate(doc):
    need(set(doc) == {"2023", "2024", "2025"})
    for year, v in doc.items():
        src = v["source"]
        need(len(src["daily_rows"]) == 92 and src["excluded_pairs"] == 0)
        need(len(src["sources"]) == 3)
        need(0 < src["shops"] <= src["pairs"] <= sum(src["daily_rows"]))
        offset = 0
        for f, m, days in zip(src["sources"], MONTHS, (31, 30, 31), strict=True):
            need(f["file"] == f"pricecatcher_{year}-{m}.csv")
            need(len(bytes.fromhex(f["sha256"])) == 32)
            need(f["duplicates"] == 0 and f["conflicts"] == 0)
            need(f["rows"] == sum(src["daily_rows"][offset : offset + days]))
            offset += days
        if year == "2023":
            bins = v["fit"]["bins"]
            need(
                0
                < sum(n for n, _ in bins.values())
                <= v["fit"]["offers"]
                <= sum(src["daily_rows"])
            )
            need(
                set(bins)
                <= {
                    f"{a}-{b}-{c}" for a in range(6) for b in range(6) for c in range(2)
                }
            )
            need(
                all(
                    n >= 0 and amount >= 0 and (n > 0 or amount == 0)
                    for n, amount in bins.values()
                )
            )
            continue
        for kind in ("observed", "complete"):
            sec = v[kind]
            need(set(sec["months"]) == set(sec["shop_days"]) == set(MONTHS))
            for m, table in sec["months"].items():
                odd = sec["odd_shop_days"][m]
                need(0 <= odd <= sec["shop_days"][m])
                need(table["all"]["selected"] + odd == 2 * table["code"]["selected"])
                check_month(table, sec["shop_days"][m], kind == "complete")
                if kind == "complete":
                    need(sec["shop_days"][m] <= v["observed"]["shop_days"][m])
                    for p, d in table.items():
                        need(
                            all(
                                t <= v["observed"]["months"][m][p][k]
                                for k, t in d.items()
                            )
                        )
        observed = totals(v["observed"])["all"]
        hist = v["hist"]
        need([g for g, n in hist] == sorted({g for g, n in hist}, reverse=True))
        need(all(n > 0 and g >= 0 for g, n in hist))
        need(observed["known"] == sum(n for _, n in hist))
        need(observed["up"] == sum(n for g, n in hist if g))
        need(observed["cost"] == sum(g * n for g, n in hist))
    return doc


def verified():
    need(corpus.digest(PLAN) == PLAN_HASH and corpus.digest(RESULT) == RESULT_HASH)
    return validate(json.loads(RESULT.read_bytes()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("--cache", type=Path, default=corpus.CACHE)
    args = parser.parse_args()
    doc = verified()
    if args.replay:
        need(doc == replay(args.cache))
    for year in ("2024", "2025"):
        d = doc[year]
        print(year)
        for kind in ("observed", "complete"):
            print(kind)
            for name, summary in totals(d[kind]).items():
                print(name, *(summary[m] for m in METRICS))
        print("Top 1% and 10%", *(concentration(d["hist"], k) for k in (1, 10)))
