"""Replay a public recent-price-drop list with a separate enrollment price source."""

from collections import Counter, OrderedDict
from dataclasses import dataclass
from hashlib import sha256

from . import catch_renew_watchlist_history as daily
from .catch_renew_watchlist_history import DAY, WEEK, need, prior, source

PLAN = daily.PLAN.with_name("catch-renew-watchlist-history-change-plan.ko.md")
PLAN_PIN = "cb2e9e101fdd61fbb4854b95f7f91e636b9329edb60f760c8e95e2aff0b993e4"
OUT = daily.OUT.with_name("catch-renew-watchlist-history-change.json")
PIN = "fb3c9ccd31bcb7c22e0fc5e22cdd27bca6bae983c972936dcf0008bb050c739b"
CAPS = (1, 10, 100, "all")
LAGS = (60, 300, 900, 3600)
FIELDS = ("unobserved", "changed", "evicted", "held", "observedAgain")


@dataclass
class Drop:
    start: int
    sku: int
    price: int
    hits: int
    end: int
    last: int


class Track:
    def __init__(self):
        self.open = {}
        self.rows = []

    def update(self, now, prices, new):
        for sku, price in prices.items():
            if sku not in self.open:
                continue
            row = self.open[sku]
            if now >= row.end:
                del self.open[sku]
            elif row.price != price:
                row.end = now
                del self.open[sku]
            else:
                row.last = now
        for sku, count in sorted(new.items()):
            need(sku not in self.open)
            row = Drop(now, sku, prices[sku], count, now + DAY, now)
            self.open[sku] = row
            self.rows.append(row)


def loss_times(rows, cap):
    """Expiry and observed changes first. Order simultaneous drops by SKU."""
    live = OrderedDict()
    removed = {}
    moves = []
    for k, row in enumerate(rows):
        moves.append((row.start, 1, k))
        moves.append((row.end, 0, k))
    for now, entering, idx in sorted(moves):
        sku = rows[idx].sku
        if not entering:
            if idx not in removed:
                need(live.pop(sku) == idx)
            continue
        need(sku not in live)
        live[sku] = idx
        if cap != "all" and len(live) > cap:
            _, gone = live.popitem(last=False)
            removed[gone] = now
    need(not live)
    return removed


def evaluate(name, rows, end):
    cohort = source.cohort(name)
    tables = {}
    for d in range(7, end // DAY):
        key = cohort(d * DAY)
        if key not in tables:
            tables[key] = {
                str(cap): {
                    str(lag): {"changes": Counter(), "events": Counter()}
                    for lag in LAGS
                }
                for cap in CAPS
            }
    for cap in CAPS:
        removed = loss_times(rows, cap)
        for i, row in enumerate(rows):
            if row.start < WEEK:
                continue
            tab = tables[cohort(row.start)][str(cap)]
            for lag in LAGS:
                due = row.start + lag
                if due >= end:
                    field = "unobserved"
                elif removed.get(i, end) <= due:
                    field = "evicted"
                elif row.end <= due:
                    field = "changed"
                else:
                    field = "held"
                for unit, weight in (("changes", 1), ("events", row.hits)):
                    if weight:
                        dst = tab[str(lag)][unit]
                        dst[field] += weight
                        if field == "held" and due <= row.last:
                            dst["observedAgain"] += weight
    return tables


def verify_table(table, total):
    need(set(table) == set(map(str, CAPS)))
    prior_cap = None
    for cap in map(str, CAPS):
        need(set(table[cap]) == set(map(str, LAGS)))
        previous = None
        for lag in map(str, LAGS):
            sets = table[cap][lag]
            need(set(sets) == {"events", "changes"})
            for unit, rec in sets.items():
                counts = Counter(rec)
                need(
                    counts.keys() <= set(FIELDS)
                    and all(type(v) is int and v >= 0 for v in rec.values())
                )
                need(sum(counts[k] for k in FIELDS[:-1]) == total[unit])
                need(counts["observedAgain"] <= counts["held"])
                need(cap != "all" or counts["evicted"] == 0)
                if prior_cap is not None:
                    less = Counter(prior_cap[lag][unit])
                    need(counts["unobserved"] == less["unobserved"])
                    need(counts["evicted"] <= less["evicted"])
                    for field in ("held", "observedAgain", "changed"):
                        need(less[field] <= counts[field])
                if previous is not None:
                    earlier = Counter(previous[unit])
                    need(counts["unobserved"] >= earlier["unobserved"])
                    for field in ("held", "observedAgain"):
                        need(earlier[field] >= counts[field])
            previous = sets
        prior_cap = table[cap]


def check(data):
    need(sha256(PLAN.read_bytes()).hexdigest() == PLAN_PIN)
    doc = prior.load(OUT, PIN)
    need(doc["plan"] == PLAN_PIN)
    for k in ("files", "inputs", "credit"):
        need(doc[k] == data[k])
    need(doc["markets"].keys() == data["markets"].keys())
    for name, market in doc["markets"].items():
        earlier = data["markets"][name]
        need(market["audit"] == earlier["audit"])
        need(market["groups"].keys() == earlier["groups"].keys())
        drops = 0
        for label, table in market["groups"].items():
            total = sum(
                v
                for k, v in table["all"]["60"]["changes"].items()
                if k != "observedAgain"
            )
            drops += total
            verify_table(
                table,
                {
                    "changes": total,
                    "events": earlier["groups"][label]["audit"].get("events", 0),
                },
            )
        need(drops == market["audit"].get("drops", 0))
    return doc
