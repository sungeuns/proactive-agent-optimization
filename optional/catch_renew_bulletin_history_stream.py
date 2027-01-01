"""Recover cohort ages and price windows without persisting personal records."""

from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from datetime import date

from .catch_renew_watchlist_history import DAY, WEEK, need, prior, source
from .catch_renew_watchlist_history_change import Track


@dataclass
class Inputs:
    rows: list
    starts: dict
    launch: dict
    end: int
    audit: Counter


def collect(stream, days):
    """Follow the same 5% cohort as Watchlist, recording actual watch age in RAM only."""
    track = Track()
    starts = {}
    launch = {}
    audit = Counter()
    watches = defaultdict(dict)
    deadline = deque()
    previous = {}
    last = -1
    for now, batch in stream:
        need(last < now < days * DAY)
        last = now
        while deadline and deadline[0][0] <= now - WEEK:
            t, sku, user = deadline.popleft()
            if watches[sku].get(user, (None,))[0] == t:
                del watches[sku][user]

        prices, personal, attempts, closing = {}, {}, {}, set()
        for kind, sku, user, price in batch:
            audit[kind] += 1
            pair = sku, user
            if kind == "view":
                if prices.setdefault(sku, price) != price:
                    prices[sku] = 0
                if personal.setdefault(pair, price) != price:
                    personal[pair] = 0
            elif kind == "cart":
                if attempts.setdefault(pair, price) != price:
                    attempts[pair] = 0
            else:
                need(kind in ("purchase", "remove_from_cart"))
                closing.add(pair)
        for sku, user in closing:
            watches[sku].pop(user, None)
        for (sku, user), price in attempts.items():
            if price == 0:
                watches[sku].pop(user, None)
        new = {}
        for sku in sorted(prices):
            if prices[sku] and sku not in launch:
                launch[sku] = (len(launch), now)
        for sku, price in prices.items():
            t, old = previous.get(sku, (-1, 0))
            previous[sku] = now, price
            if not (0 < price < old and now - t <= DAY):
                continue

            new[sku] = 0
            if now >= WEEK:
                audit["drops"] += 1
            for user, (start, base, certain) in list(watches[sku].items()):
                if not old * 100 > base * 95 >= price * 100:
                    continue
                del watches[sku][user]
                if now < WEEK:
                    audit["viewWarmup"] += 1
                elif (sku, user) in personal:
                    audit["sameSecondView"] += 1
                else:
                    starts.setdefault((now, sku), []).append((start, certain))
                    new[sku] += 1
        if prices:
            track.update(now, prices, new)
        for (sku, user), base in personal.items():
            if base and (sku, user) not in closing:
                watches[sku][user] = now, base, prices[sku] == base
                deadline.append((now, sku, user))
                audit["viewStarts"] += 1
            else:
                watches[sku].pop(user, None)
    need(sum(r.hits for r in track.rows) == sum(map(len, starts.values())))
    return Inputs(track.rows, starts, launch, days * DAY, audit)


def read(folder):
    counts = {}
    data = {}
    for name, dates in source.DATES.items():
        a, b = map(date.fromisoformat, dates)
        days = (b - a).days + 1
        data[name] = collect(prior.timeline(folder, name, counts), days)
    return data, counts
