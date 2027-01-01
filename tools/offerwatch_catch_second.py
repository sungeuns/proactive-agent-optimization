"""Optional extended observation for a second missed event in the offline pilot."""

from tools import offerwatch_catch as wire
from tools.offerwatch_catch import decode, encode, label, need, number, price

VERSION = "OfferWatch-Catch-2"


def publish(series, tick, tables):
    number(tick)
    need(type(tables) is list and 1 <= len(tables) <= min(4, tick + 1))
    # Validate each input with the single-repair publisher.
    base = wire.publish(series, tick, tables[-3:])
    if len(tables) < 4:
        return base
    first, second, third, now = tables
    wire.publish(series, tick - 1, tables[:3])
    first_names = {k.lower(): k for k in first}
    rows = wire.parse(base, series, tick) if base else {}
    for key, cost in now.items():
        need(first_names.get(key.lower(), key) == key)
        if key in first and key in second and key in third:
            tail = [second[key], third[key], cost]
            if first[key] > max(tail):
                rows[key] = [first[key], *tail]
    if not rows:
        return b""
    return encode([VERSION, series, tick, sorted(rows.items())])


def parse(packet, series, tick):
    label(series)
    number(tick)
    need(type(packet) is bytes and 0 < len(packet) <= wire.LIMIT)
    message = decode(packet)
    need(type(message) is list and len(message) == 4)
    if message[0] == wire.VERSION:
        return wire.parse(packet, series, tick)
    need(message[:3] == [VERSION, series, tick] and tick >= 3)
    number(message[2])
    items = message[3]
    need(type(items) is list and 0 < len(items) <= wire.SKUS)
    prices = {}
    spellings = set()
    last = ""
    for row in items:
        need(type(row) is list and len(row) == 2)
        key, seq = row
        label(key)
        need(key > last and key.lower() not in spellings)
        last = key
        spellings.add(key.lower())
        need(type(seq) is list and 2 <= len(seq) <= 4)
        for cost in seq:
            price(cost)
        need(seq[0] > max(seq[1:]))
        prices[key] = seq
    need(encode(message) == packet)
    return prices
