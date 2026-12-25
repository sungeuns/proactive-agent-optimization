"""Synthetic one-day offer watches. No scraped prices, consumer data or fitted rates."""

from __future__ import annotations

from random import Random
from typing import NamedTuple

DAY = 86400
HOUR = 3600
SEEDS = (6101, 7823, 9461)
SPLITS = {"train": range(60), "dev": range(60, 72), "holdout": range(72, 90)}
CASES = 800
# Currency amounts use minor units, including whole KRW and JPY.
GOODS = (
    ("mattress", "KRW", 910000, 40000),
    ("headphones", "USD", 18900, 599),
    ("shoes", "EUR", 9900, 499),
    ("coffee", "JPY", 2800, 530),
    ("monitor", "USD", 35900, 1999),
    ("jacket", "KRW", 139000, 3500),
)
# Designed challenge mix, not estimates of retail prevalence.
MIX = (
    ("ordinary",) * 25
    + ("flash",) * 10
    + ("no_change",) * 9
    + ("sibling",) * 6
    + ("checkout",) * 7
    + ("restock",) * 6
    + ("correction",) * 5
    + ("replica_lag",) * 6
    + ("burst_loss",) * 7
    + ("withdrawal",) * 6
    + ("offline",) * 5
    + ("replay",) * 4
    + ("second_chance",) * 4
)


class Revision(NamedTuple):
    at: int
    price: int
    delivery: int
    fees: int
    sku: str
    currency: str
    stock: bool
    allowed: bool
    known: bool
    expires: int


class Case(NamedTuple):
    id: str
    merchant: str
    scenario: str
    product: str
    currency: str
    limit: int
    opt_in: bool
    revoke: int
    page_lag: int
    quote_lag: int
    callback_blackout: tuple[int, int]
    service_down: tuple[int, int]
    device_offline: tuple[int, int]
    transit: int
    revisions: tuple[Revision, ...]
    # (attempt at publisher, revision number, received second or -1 for loss)
    packets: tuple[tuple[int, int, int], ...]


def around(r, t, duration):
    start = max(0, t - r.randrange(duration))
    return start, start + duration


def histories(split, seed, count=CASES, merchants=None):
    """Independent merchant streams. Campaign hour, shipping and outages cluster by store."""
    for m in list(SPLITS[split])[:merchants]:
        rng = Random(seed * 1000 + m)
        name = f"{seed}-{m:02}"
        goods = GOODS[m % len(GOODS)]
        peak = rng.choice((8, 12, 12, 17, 20, 20)) * HOUR
        markup = rng.randrange(85, 121)
        reliability = rng.choice((1, 5, 10, 25, 60))  # isolated losses per thousand
        lag = rng.choice((0, 0, 2, 8, 30, 120))
        outage = around(rng, peak, rng.randrange(600, 5401))
        for i in range(count):
            yield generate(rng, name, i, goods, peak, markup, reliability, lag, outage)


def generate(r, name, i, goods, peak, markup, loss, lag, outage):
    kind = r.choice(MIX)
    product, currency, base, postage = goods
    price = base * markup * r.randrange(90, 111) // 10000
    limit = price * r.randrange(72, 96) // 100
    t = (
        peak + r.randrange(-2400, 2401)
        if r.randrange(100) < 65
        else r.randrange(900, DAY - 900)
    )
    length = r.choice((1800, 3600, 7200, 14400, 43200))
    if kind == "flash":
        length = r.randrange(60, 901)
    elif kind == "second_chance":
        length = r.randrange(180, 1201)
    end = min(DAY, t + length)
    consent = r.randrange(100) >= 4
    revoke = DAY
    if kind == "withdrawal":
        consent = True
        revoke = t + r.randrange(-30, 151)
    elif r.randrange(100) < 8:
        revoke = r.randrange(1, DAY)
    page_lag = lag + r.choice((0, 10, 30, 120, 300, 900, 1800))
    quote_lag = r.choice((0, 0, 0, 1, 3, 10, 30))
    if kind == "replica_lag":
        page_lag = r.randrange(900, 5401)
        quote_lag = r.randrange(45, 301)
    down = (0, 0)
    if kind == "burst_loss":
        outage = around(r, t, r.randrange(300, 7201))
        down = around(r, t, r.randrange(60, 1201))
    elif r.randrange(100) < 6:
        down = around(r, t, r.randrange(30, 901))
    offline = (0, 0)
    if kind == "offline" or r.randrange(100) < 5:
        offline = t - 60, t + r.randrange(60, 10801)
    transit = r.choice((1, 2, 3, 5, 10, 20, 60, 180))
    initial = Revision(0, price, postage, 0, "A", currency, True, True, True, DAY)
    revisions = [initial]
    if kind != "no_change":
        amount = price * r.randrange(56, 89) // 100
        shipping = r.choice((0, 0, postage, postage * 2))
        fees = r.choice((0, 0, 0, amount // 20))
        promo = Revision(
            t,
            amount,
            shipping,
            fees,
            "A",
            currency,
            r.randrange(100) >= 5,
            r.randrange(100) >= 6,
            r.randrange(100) >= 4,
            end,
        )
        if kind == "sibling":
            promo = promo._replace(sku="B")
        if kind == "checkout":
            issue = r.randrange(4)
            promo = promo._replace(
                price=limit,
                delivery=postage if issue == 0 else 0,
                fees=0,
                known=issue != 1,
                allowed=issue != 2,
                currency="CAD" if issue == 3 else currency,
            )
        if kind in ("restock", "correction", "second_chance", "withdrawal"):
            promo = promo._replace(
                price=limit,
                delivery=0,
                fees=0,
                allowed=True,
                known=True,
                stock=kind != "restock",
            )
        revisions.append(promo)
        if kind == "restock":
            revisions.append(promo._replace(at=t + r.randrange(60, 601), stock=True))
        elif kind == "correction":
            # Unannounced rollback before the advertised expiry.
            revisions.append(initial._replace(at=t + r.randrange(5, 181)))
        if kind != "correction" and end < DAY:
            revisions.append(initial._replace(at=end))
        if kind == "second_chance" and end + 300 < DAY:
            later = r.randrange(end + 300, min(DAY, end + 10801))
            revisions.append(promo._replace(at=later, price=limit - 1, expires=DAY))
    packets = []
    for rev, state in enumerate(revisions[1:], 1):
        # A retry carries the same revision. Acknowledgements can also be lost.
        retries = (0, 5, 30, 120, 600) if kind == "replay" else (0, 30, 300)
        for offset in retries:
            sent = state.at + offset
            if not consent or sent >= revoke:
                break
            delay = r.choice((1, 2, 3, 5, 15, 30, 60, 300, 1200))
            lost = outage[0] <= sent < outage[1] or r.randrange(1000) < loss
            packets.append((sent, rev, -1 if lost else sent + delay))
            if not lost and kind != "replay" and r.randrange(100) >= 8:
                break
    return Case(
        f"{name}-{i:03}",
        name,
        kind,
        product,
        currency,
        limit,
        consent,
        revoke,
        page_lag,
        quote_lag,
        outage,
        down,
        offline,
        transit,
        tuple(revisions),
        tuple(packets),
    )
