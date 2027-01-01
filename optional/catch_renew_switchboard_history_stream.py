"""Count distinct public price changes alongside the frozen enrollment cohort."""

from collections import defaultdict
from datetime import date

from .catch_renew_bulletin_history_stream import collect
from .catch_renew_watchlist_history import DAY, WEEK, prior, source


def changes(stream, ticks):
    last = {}
    for now, batch in stream:
        seen = {}
        for kind, sku, _, price in batch:
            if kind == "view" and seen.setdefault(sku, price) != price:
                seen[sku] = 0
        for sku, price in seen.items():
            when, old = last.get(sku, (-1, 0))
            if now >= WEEK and price and old and old != price and now - when <= DAY:
                ticks[sku].append(now)
            last[sku] = now, price
        yield now, batch


def read(folder):
    counts, markets = {}, {}
    for name, dates in source.DATES.items():
        a, b = map(date.fromisoformat, dates)
        ticks = defaultdict(list)
        data = collect(
            changes(prior.timeline(folder, name, counts), ticks), (b - a).days + 1
        )
        markets[name] = data, ticks
    return markets, counts
