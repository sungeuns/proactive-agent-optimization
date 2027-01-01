"""The merchant proposes dates. Only independent daily receipts count."""

if __package__:
    from . import offerwatch_renew_usual as model
else:
    import offerwatch_renew_usual as model


def suggest(prices):
    model.valid(prices)
    days = [i for i, v in enumerate(prices) if v is not None]
    model.need(len(days) >= 5)
    first = sorted(days, key=lambda i: (prices[i], i), reverse=True)[:5]
    return sum(1 << i for i in first)


def order(bits):
    model.need(type(bits) is int and 0 < bits < 128 and bits.bit_count() == 5)
    return sorted(range(6), key=lambda i: (bool(bits & (1 << i)), i), reverse=True)


def verify(bits, yesterday, target, read, limit):
    """Yesterday already checked. Read up to limit older positions on device."""
    model.need(type(limit) is int and 0 <= limit <= 6 and model.amount(yesterday))
    model.need(type(target) is int and 0 < target <= 2 * model.MAX)
    support = int(yesterday >= target)
    taking = []
    for i in order(bits)[:limit]:
        value = read(i)
        model.need(value is None or model.amount(value))
        taking.append(i)
        support += int(value is not None and value >= target)
        if support == 5:
            break
    return {"verified": support >= 5, "read": taking}
