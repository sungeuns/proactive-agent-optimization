"""Alternative representations for a fixed, ordered, previously verified catalog."""

import gzip

from . import lantern_flash as f

need = f.need


def cost(doc):
    return len(gzip.compress(f.encode(doc), compresslevel=6, mtime=0))


def pack(doc, current_prices):
    """Choose over the entire response, retaining the ordinary format on ties."""
    if "head" in doc or not doc["steps"]:
        return doc
    slots = {k: i for i, k in enumerate(sorted(current_prices))}
    sparse = []
    dense = []
    for n, at, changes, stamp in doc["steps"]:
        delta = [0] * len(slots)
        pairs = []
        for k, before, after in changes:
            delta[slots[k]] = after - before
            pairs.append([slots[k], after - before])
        sparse.append([n, at, 0, pairs, stamp])
        dense.append([n, at, 1, delta, stamp])
    return min(
        doc, doc | {"v": 2, "steps": sparse}, doc | {"v": 2, "steps": dense}, key=cost
    )


def differences(kind, body, count):
    need(type(kind) is int and kind in (0, 1))
    need(type(body) is list and len(body) <= count)
    if kind == 1:
        need(len(body) == count)
        for i, d in enumerate(body):
            need(type(d) is int)
            if d:
                yield i, d
    else:
        last = -1
        for pair in body:
            need(type(pair) is list and len(pair) == 2)
            i, d = pair
            need(type(i) is int and last < i < count and type(d) is int and d)
            last = i
            yield i, d


def expand(doc, previous_prices):
    """Restore every intervening observation. Caller verifies the initial and each new snapshot."""
    need(type(doc["v"]) is int and doc["v"] == 2)
    need(type(doc["steps"]) is list and 1 <= len(doc["steps"]) <= 32)
    prices = previous_prices.copy()
    keys = sorted(prices)
    steps = []
    for row in doc["steps"]:
        need(type(row) is list and len(row) == 5)
        n, at, kind, body, stamp = row
        changes = []
        for i, d in differences(kind, body, len(keys)):
            sku = keys[i]
            amount = prices[sku] + d
            f.positive(amount)
            changes.append([sku, prices[sku], amount])
            prices[sku] = amount
        steps.append([n, at, changes, stamp])
    return doc | {"v": 1, "steps": steps}
