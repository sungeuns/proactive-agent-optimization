"""Order one host-approved group of equally ranked checkout candidates."""

import re


def _valid(sku):
    return type(sku) is str and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", sku)


def rotate(skus, after=None):
    """Return a new list starting after the last attempted SKU, wrapping once.

    Supply the current authorized list in its stable order. The host scopes the
    cursor to one user, shop and priority group, and enforces all visit, time
    and call limits. A removed cursor never adds an item to the current list.
    """
    if type(skus) not in (list, tuple) or len(skus) > 100:
        raise ValueError("Expected up to 100 candidate SKUs")
    items = list(skus)
    if not all(map(_valid, items)) or len(set(items)) != len(items):
        raise ValueError("Expected distinct ASCII SKUs")
    if after is None:
        return items
    if not _valid(after):
        raise ValueError("Invalid SKU cursor")
    if after not in items:
        return items
    pivot = items.index(after) + 1
    return items[pivot:] + items[:pivot]
