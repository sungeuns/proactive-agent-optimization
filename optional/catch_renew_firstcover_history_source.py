"""Replay the same synthetic FirstBasket watches at two later observations, storing only counts."""

import json
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import date
from multiprocessing import get_context
from pathlib import Path

from . import catch_renew_firstbasket_history_source as sim

ROOT, need, data = sim.ROOT, sim.need, sim.data
PLAN = ROOT / "research/catch-renew-firstcover-history-plan.ko.md"
GAP, FEE, FREE = sim.GAP, sim.FEE, sim.LIMIT
LAGS = (1, 2)
RULES = {"base": FREE, "higher": 5500}
PERCENT = (1, 10)
RANKS = ("original", "distance", "history")
STATES = ("underQuote", "budgetOnly", "overBudget", "off", "unknown")
METHODS = (
    "waive",
    "bridge",
    "total100",
    "total300",
    "total700",
    "coupon300",
    "coupon700",
    "net300",
    "net700",
)
FIELDS = "restored broken grants amount netLoss extra kept"
METRICS = "equal under budgetOnly overBudget becamePaid cheaperOver dearerBelow eligibleWaive goodsUpWithLostFree totalJump"
OBS = "candidates free off unknown ready"
ORDER = "allocated restored amount"


def pins():
    return {"plan": sim.SHA(PLAN), "code": sim.SHA(Path(__file__)), "base": sim.pins()}


@dataclass(frozen=True, slots=True)
class Offer:
    goods: int
    quote: int
    budget: int
    previously_paid: bool


def candidate(totals):
    """Replay only through the return, without access to the next observation."""
    need(len(totals) == GAP + 1 and totals[0] > 0)
    initial = sim.shipping(totals[0], FREE)
    reason = sim.direct(totals, FREE)
    if not reason:
        return 0, None
    last = totals[-1]
    quote = sim.shipping(last, FREE)
    need(last > 0 and quote <= initial)
    return reason, Offer(last, quote, initial, any(0 < x < FREE for x in totals[:-1]))


def selections(offers):
    """Only offers that were free to ship can be protected under the shipping-only policy."""
    free = [i for i, o in enumerate(offers) if o.goods >= FREE]
    orders = {
        "original": free,
        "distance": sorted(free, key=lambda i: offers[i].goods),
        "history": sorted(
            free, key=lambda i: (not offers[i].previously_paid, offers[i].goods)
        ),
    }
    return {
        str(rate): {
            name: ids[: len(free) * rate // 100] for name, ids in orders.items()
        }
        for rate in PERCENT
    }


def cap(delta, ceiling):
    return delta if 0 < delta <= ceiling else 0


def policies(o, goods, threshold):
    """Yield face subsidy and resulting payable amount. No personal limit in the pricing rule."""
    current = sim.shipping(goods, threshold)
    gap = current - o.quote
    waiver = FEE if o.goods >= FREE and goods < threshold and goods <= o.quote else 0
    for support in (
        waiver,
        cap(gap, waiver),
        cap(gap, 100),
        cap(gap, 300),
        cap(gap, FEE),
    ):
        yield support, current - support
    for after in (False, True):
        for face in (300, 700):
            award = min(goods, face)
            yield (
                award,
                (sim.shipping(goods - award, threshold) if after else current - award),
            )


def status(o, later):
    """States in the stable-rule cross-tabulation."""
    if later <= 0:
        return 3 if later == data.OFF else 4
    current = sim.shipping(later, FREE)
    return 0 if current <= o.quote else 1 if current <= o.budget else 2


def rule():
    return {
        "outcomes": data.tally(METRICS),
        "methods": {m: data.tally(FIELDS) for m in METHODS},
        "places": {
            str(rate): {"oracle": 0, "choices": {r: data.tally(ORDER) for r in RANKS}}
            for rate in PERCENT
        },
    }


def record():
    return {
        "truth": [0] * 4,
        "lost": [0, 0],
        "paired": [[0] * len(STATES) for _ in STATES],
        "next": {
            str(lag): {"sample": data.tally(OBS), "rules": {k: rule() for k in RULES}}
            for lag in LAGS
        },
    }


def count(row, o, goods, threshold):
    v = row["outcomes"]
    due = sim.shipping(goods, threshold)
    lost = o.goods >= FREE and goods < threshold
    key = (
        "equal"
        if due == o.quote
        else "under"
        if due < o.quote
        else "budgetOnly"
        if due <= o.budget
        else "overBudget"
    )
    v[key] += 1
    v["becamePaid"] += lost
    v["cheaperOver"] += goods < o.goods and due > o.quote
    v["dearerBelow"] += goods > o.goods and due < o.quote
    v["eligibleWaive"] += lost and goods <= o.quote
    v["goodsUpWithLostFree"] += lost and goods > o.goods
    v["totalJump"] += max(due - o.quote, 0)
    bridge = 0
    for method, (award, result) in zip(
        METHODS, policies(o, goods, threshold), strict=True
    ):
        s = row["methods"][method]
        need(award >= 0 and result >= 0)
        s["kept"] += result <= o.quote
        s["restored"] += result <= o.quote < due
        s["broken"] += due <= o.quote < result
        s["grants"] += award > 0
        s["amount"] += award
        s["netLoss"] += result > due
        s["extra"] += max(result - due, 0)
        if method == "bridge":
            bridge = award
    need(bridge == (max(due - o.quote, 0) if lost and goods <= o.quote else 0))
    return bridge


def score(row, offers, selected, future):
    sample = row["sample"]
    n = len(offers)
    sample["candidates"] += n
    sample["free"] += sum(o.goods >= FREE for o in offers)
    sample["off"] += future.count(data.OFF)
    sample["unknown"] += future.count(0)
    sample["ready"] += sum(x > 0 for x in future)
    for rule_name, threshold in RULES.items():
        part = row["rules"][rule_name]
        support = [
            count(part, o, x, threshold) if x > 0 else 0
            for o, x in zip(offers, future, strict=True)
        ]
        available = sum(s > 0 for s in support)
        for rate, picks in selected.items():
            bucket = part["places"][rate]
            bucket["oracle"] += min(available, len(picks["original"]))
            for name, index in picks.items():
                c = bucket["choices"][name]
                c["allocated"] += len(index)
                c["restored"] += sum(support[j] > 0 for j in index)
                c["amount"] += sum(support[j] for j in index)


def later(group, t):
    """Any known unavailable line vetoes the quote; missing prices supply no evidence."""
    items = [prices[t] for prices in group]
    if data.OFF in items:
        return data.OFF
    return sum(items) if min(items) > 0 else 0


def cohort(row, eligible, width, j, remaining):
    offers = []
    indices = []
    for idx in range(0, len(eligible) - width + 1, width):
        lines = eligible[idx : idx + width]
        sums = sim.full(zip(*(line[j : j + GAP + 1] for line in lines), strict=True))
        reason, offer = candidate(sums)
        row["truth"][reason] += 1
        if offer is not None:
            indices.append(idx)
            offers.append(offer)
    selected = selections(offers)
    outcomes = []
    for lag in LAGS:
        if lag > remaining:
            row["lost"][lag - 1] += len(offers)
            continue
        after = [later(eligible[idx : idx + width], j + GAP + lag) for idx in indices]
        score(row["next"][str(lag)], offers, selected, after)
        outcomes.append([status(o, x) for o, x in zip(offers, after, strict=True)])
    if len(outcomes) == 2:
        for a, b in zip(*outcomes, strict=True):
            row["paired"][a][b] += 1


def analyze(tables):
    series = sim.project(tables)
    sizes = {str(w): record() for w in sim.WIDTHS}
    for j in range(len(tables) - GAP):
        eligible = [line for line in series if line[j] > 0]
        for w in sim.WIDTHS:
            cohort(sizes[str(w)], eligible, w, j, len(tables) - 1 - j - GAP)
    return sizes


def study(name, files, root):
    wool = name == "wool"
    stores = (1002, 1003) if wool else (0, 205)
    panels = {s: [] for s in stores}
    audits = {s: data.tally("rows badKey duplicates empty") for s in stores}
    days = [date.fromisoformat(r["day"]).toordinal() for r in files]
    need(days == sorted(set(days)))
    lines = 0
    for meta in files:
        parts, n = data.panel(root, meta, wool, stores, audits)
        lines += n
        for s in stores:
            panels[s].append(parts[s])
    return {
        "lines": lines,
        "files": len(days),
        "days": {
            str(lag): sorted(
                {days[k + lag] - days[k] for k in range(GAP, len(days) - lag)}
            )
            for lag in LAGS
        },
        "stores": {str(s): analyze(panels.pop(s)) for s in stores},
    }


def capture(root):
    with ProcessPoolExecutor(max_workers=4, mp_context=get_context("spawn")) as pool:
        tasks = {k: pool.submit(study, k, v, root) for k, v in data.files().items()}
        return {"sources": pins(), "markets": {k: v.result() for k, v in tasks.items()}}


if __name__ == "__main__":
    print(
        json.dumps(capture(ROOT / "artifacts"), sort_keys=True, separators=(",", ":"))
    )
