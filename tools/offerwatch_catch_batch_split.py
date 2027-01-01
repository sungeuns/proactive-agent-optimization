"""Disjoint requests for a fixed set of equally urgent, enduring offers."""

from tools import offerwatch_catch_gap_catalog as catalog


def split(skus, visits):
    """Partition the already approved sorted SKU list. No new SKU or visit."""
    approved = catalog.scope(skus)
    catalog.need(type(skus) is list and approved == skus)
    catalog.need(type(visits) is int and 1 <= visits <= min(16, len(skus)))
    size, extra = divmod(len(skus), visits)
    windows = []
    start = 0
    for i in range(visits):
        stop = start + size + (i < extra)
        windows.append(approved[start:stop])
        start = stop
    return windows
