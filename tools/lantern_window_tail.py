"""One permitted follow-up when the public tagged set fits two pages."""

from . import lantern_channel as c
from . import lantern_window as w
from .lantern_cart import integer, need
from .lantern_channel_watch import footer

POLICIES = ("page", "overlap", "tail", "reverse")


def path(previous, n, policy):
    need(integer(n) and 100 < n <= 200 and policy in POLICIES)
    base = w.route("tagged", previous, 1)
    if policy == "reverse":
        return base.replace("&order=asc", "&order=desc")
    if policy == "page" or n == 200:
        return w.route("tagged", previous, 1, 2)
    offset = 99 if policy == "overlap" else n - 100
    return base.removesuffix("&page=1") + f"&offset={offset}"


def two(watch, link, previous, *, fetch, clock, permit, policy="tail"):
    """Use the last full page as a positive lookup only. Never certify a snapshot."""
    reads = 0
    try:
        need(policy in POLICIES)
        first = []

        def initial(url):
            nonlocal reads
            reads += 1
            first.append(fetch(url))
            return first[0]

        start = clock()
        need(integer(start) and integer(previous) and previous <= start)
        observed = w.lookup(
            watch, link, previous, "tag", clock=clock, permit=permit, fetch=initial
        )
        if observed.state != "partial" or first[0].total > 200:
            return observed
        first = first[0]
        n = first.total
        query = path(previous, n, policy)
        need(permit("tag") is True)
        before = clock()
        need(
            integer(before) and start <= before <= min(watch.until - 600, start + 5000)
        )
        reads += 1
        second = fetch(query)
        need(permit("tag") is True)
        finish = clock()
        need(
            integer(finish) and before <= finish <= min(watch.until - 600, start + 5000)
        )
        need(
            type(second) is c.Page
            and second.merchant == watch.merchant
            and second.path == query
            and second.fresh is True
        )
        need(integer(second.total) and second.total == n and type(second.rows) is list)
        count = {
            "page": n - 100,
            "overlap": min(n - 99, 100),
            "tail": 100,
            "reverse": 100,
        }[policy]
        need(len(second.rows) == count)
        last = None
        prior = {r["id"]: (r["sku"], r["permalink"]) for r in first.rows}
        html = None
        for row in second.rows:
            need(type(row) is dict and integer(row["id"]) and row["id"] > 0)
            rid = row["id"]
            need(last is None or (rid < last if policy == "reverse" else rid > last))
            last = rid
            need(type(row["sku"]) is str and type(row["permalink"]) is str)
            if rid in prior:
                need(prior[rid] == (row["sku"], row["permalink"]))
            if rid == watch.item:
                need(
                    row["sku"] == watch.sku
                    and row["permalink"] == link
                    and row["type"] == "simple"
                    and row["is_password_protected"] is False
                )
                html = footer(row["short_description"])
            else:
                need(row["sku"] != watch.sku and row["permalink"] != link)
        if html is None:
            return w.Lookup("unseen", reads)
        return w.Lookup("found" if html else "empty", reads, html)
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        RecursionError,
        OverflowError,
        IndexError,
        OSError,
    ):
        return w.Lookup("hold", reads)
