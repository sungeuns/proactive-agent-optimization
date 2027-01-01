"""Worst-case funding per public free-shipping quote, replayed before outcomes are read."""

import json
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

from . import catch_renew_firstcover_history_source as first

sim, need = first.sim, first.need
ROOT, FREE, FEE, GAP = first.ROOT, first.FREE, first.FEE, first.GAP
PLAN = ROOT / "research/catch-renew-firstcover-history-reserve-plan.ko.md"
CEILINGS = (FREE, FREE + 500)
LATER = (FREE, FREE + 1, FREE + 500)
RANKS = (*first.RANKS, "least")
SUPPORT = "orders needed full steps"
RISK = "breaches shortage backed"
AMOUNT = "funded reserved restored amount"
BEFORE = "free exposed unfiltered filtered exact"


def pins():
    return {
        "source": sim.SHA(Path(__file__)),
        "plan": sim.SHA(PLAN),
        "parent": first.pins(),
    }


def exposure(quote, ceiling):
    """Maximum Q excess from a delivery fee while the item sum remains at most Q."""
    need(
        type(quote) is int
        and type(ceiling) is int
        and quote >= FREE
        and ceiling >= FREE
    )
    return max(0, min(FEE, ceiling - 1 + FEE - quote))


def necessary(quote, goods, threshold):
    if goods <= 0 or goods > quote or goods >= threshold:
        return 0
    return max(0, goods + FEE - quote)


def coupons(quote, goods):
    if goods <= 0:
        return None
    gap = goods + (FEE if goods < FREE else 0) - quote
    if not 0 < gap <= FEE:
        return None
    fixed = min(goods, FEE)
    band = min(goods, next(step for step in (100, 300, 700) if gap <= step))
    need(gap <= band <= fixed)
    return (gap, fixed, band)


def schedules(offers, ceiling):
    amounts = [exposure(o.quote, ceiling) for o in offers]
    exposed = [i for i, a in enumerate(amounts) if a]
    orders = {
        "original": exposed,
        "distance": sorted(exposed, key=lambda i: offers[i].goods),
        "history": sorted(
            exposed, key=lambda i: (not offers[i].previously_paid, offers[i].goods)
        ),
        "least": sorted(exposed, key=lambda i: amounts[i]),
    }
    pool = {}
    for rate in first.PERCENT:
        money = len(offers) * rate // 100 * FEE
        methods = {}
        for name, order in orders.items():
            left = money
            selected = []
            for i in order:
                if amounts[i] <= left:
                    left -= amounts[i]
                    selected.append(i)
            methods[name] = (selected, money - left)
        pool[str(rate)] = (money, methods)
    return amounts, pool


def empty():
    return {
        "bounds": data(BEFORE),
        "risk": {str(t): data(RISK) for t in LATER},
        "allocation": {
            str(rate): {"pool": 0, "choices": {name: data(AMOUNT) for name in RANKS}}
            for rate in first.PERCENT
        },
    }


def data(text):
    return dict.fromkeys(text.split(), 0)


def record():
    return {
        str(lag): {
            "coupons": data(SUPPORT),
            "caps": {str(h): empty() for h in CEILINGS},
        }
        for lag in first.LAGS
    }


def observe(row, details, offers, after, cap):
    amounts, schedules_by_rate = details
    f = row["bounds"]
    f["free"] += len(amounts)
    f["exposed"] += sum(a > 0 for a in amounts)
    f["unfiltered"] += len(amounts) * FEE
    f["filtered"] += sum(FEE for a in amounts if a)
    f["exact"] += sum(amounts)
    for threshold in LATER:
        cost = [
            necessary(o.quote, p, threshold) for o, p in zip(offers, after, strict=True)
        ]
        r = row["risk"][str(threshold)]
        for price, limit in zip(cost, amounts, strict=True):
            r["breaches"] += price > limit
            r["shortage"] += max(price - limit, 0)
            r["backed"] += 0 < price <= limit
            need(threshold > cap or price <= limit)
        if threshold == cap:
            for rate, (money, strategy) in schedules_by_rate.items():
                p = row["allocation"][rate]
                p["pool"] += money
                for key, (selected, held) in strategy.items():
                    w = p["choices"][key]
                    w["funded"] += len(selected)
                    w["reserved"] += held
                    w["restored"] += sum(cost[i] > 0 for i in selected)
                    w["amount"] += sum(cost[i] for i in selected)


def make_offers(eligible, j, w):
    offers = []
    idx = []
    for i in range(0, len(eligible) - w + 1, w):
        groups = list(
            zip(*(ln[j : j + GAP + 1] for ln in eligible[i : i + w]), strict=True)
        )
        sums, _ = sim.changed(groups)
        if sim.folded(sums):
            # Eligibility is computed independently of the first replay's direct rule.
            a, b = sums[0], sums[-1]
            offers.append(
                first.Offer(
                    b,
                    b + (b < FREE) * FEE,
                    a + (a < FREE) * FEE,
                    any(0 < n < FREE for n in sums[:-1]),
                )
            )
            idx.append(i)
    return offers, idx


def cohort(row, eligible, j, w, last):
    offers, idx = make_offers(eligible, j, w)
    free = [o for o in offers if o.goods >= FREE]
    schedules_by_cap = {h: schedules(free, h) for h in CEILINGS}
    for lag in first.LAGS:
        t = j + GAP + lag
        if t >= last:
            continue
        current = row[str(lag)]
        after = []
        for i, offer in zip(idx, offers, strict=True):
            numbers = [line[t] for line in eligible[i : i + w]]
            g = sum(numbers) if min(numbers) > 0 else 0
            if offer.goods >= FREE:
                after.append(g)
            quote = coupons(offer.quote, g)
            if quote:
                diff, fixed, step = quote
                m = current["coupons"]
                m["orders"] += 1
                m["needed"] += diff
                m["full"] += fixed
                m["steps"] += step
        for h in CEILINGS:
            observe(current["caps"][str(h)], schedules_by_cap[h], free, after, h)


def analyze(tables):
    series = sim.project(tables)
    sizes = {str(w): record() for w in sim.WIDTHS}
    for j in range(len(tables) - GAP):
        eligible = [line for line in series if line[j] > 0]
        for w in sim.WIDTHS:
            cohort(sizes[str(w)], eligible, j, w, len(tables))
    return sizes


def study(name, files, root):
    wool = name == "wool"
    stores = (1002, 1003) if wool else (0, 205)
    panels = {s: [] for s in stores}
    audits = {s: first.data.tally("rows badKey duplicates empty") for s in stores}
    for meta in files:
        parts, _ = first.data.panel(root, meta, wool, stores, audits)
        for s in stores:
            panels[s].append(parts[s])
    return {str(s): analyze(panels.pop(s)) for s in stores}


def capture(root):
    with ProcessPoolExecutor(max_workers=4, mp_context=get_context("spawn")) as pool:
        tasks = {
            k: pool.submit(study, k, v, root) for k, v in first.data.files().items()
        }
        return {"sources": pins(), "markets": {k: v.result() for k, v in tasks.items()}}


if __name__ == "__main__":
    print(
        json.dumps(capture(ROOT / "artifacts"), sort_keys=True, separators=(",", ":"))
    )
