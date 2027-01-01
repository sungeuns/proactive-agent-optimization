"""One bounded WooCommerce lookup, with explicit choice of disclosure.

The host authorizes a mode before issuing requests. No automatic broadening
on a miss. A returned description requires the ordinary cart and consent checks.
"""

from dataclasses import dataclass

from . import lantern_channel as c
from .lantern_cart import integer, need
from .lantern_channel_watch import footer

MODES = ("list", "recent", "tag", "pages", "tagged", "block", "one", "search")
PUBLIC = ("list", "recent", "tag", "pages", "tagged", "search")
LIMIT = 100


def numbers(item):
    need(integer(item) and 0 < item <= 999999900)
    low = (item - 1) // LIMIT * LIMIT + 1
    return range(low, low + LIMIT)


def route(mode, previous, item, page=1):
    need(mode in MODES and integer(page) and 1 <= page <= 5)
    need(page == 1 or mode in ("pages", "tagged"))
    path = c.path(previous)
    if mode == "recent":
        path = path.replace("orderby=id&order=asc", "orderby=modified&order=desc")
    if mode in ("one", "block"):
        ids = numbers(item)
        path = (
            c.BASE
            + "&include="
            + ",".join(map(str, ids if mode == "block" else [item]))
        )
    path += "&type=simple"
    if mode in ("tag", "tagged"):
        path += "&tag=ow-coupons"
    if mode == "search":
        path += "&search=data-ow-code"
    return path + f"&page={page}"


@dataclass(frozen=True)
class Lookup:
    state: str
    requests: int
    html: str | None = None


def lookup(watch, link, previous, mode, *, clock, permit, fetch, max_pages=1):
    """Search for a positive match, never infer absence from a partial page.

    permit(mode) must approve this precise disclosure mode at every call.
    No shared high-water mark is advanced by this function.
    """
    reads = 0
    try:
        need(type(watch) is c.Subscription and type(mode) is str and mode in MODES)
        need(type(link) is str and 0 < len(link) <= 2048)
        need(
            integer(max_pages)
            and 1 <= max_pages <= 5
            and (max_pages == 1 or mode in ("pages", "tagged"))
        )
        watch.watch("pending", (watch.until + 999) // 1000)
        start = clock()
        need(integer(start) and integer(previous) and watch.start <= previous <= start)
        last = start

        def allowed():
            nonlocal last
            need(permit(mode) is True)
            t = clock()
            need(integer(t) and last <= t <= min(start + 5000, watch.until - 600))
            last = t

        seen = set()
        count = None
        tail = 0
        for p in range(1, max_pages + 1):
            url = route(mode, previous, watch.item, p)
            allowed()
            reads += 1
            page = fetch(url)
            allowed()
            need(
                type(page) is c.Page
                and page.fresh is True
                and page.path == url
                and page.merchant == watch.merchant
            )
            n = page.total
            need(integer(n) and type(page.rows) is list)
            if count is None:
                count = n
            need(n == count and len(page.rows) == min(LIMIT, n - (p - 1) * LIMIT))
            need(mode != "one" or n <= 1)
            need(mode != "block" or n <= LIMIT)
            html = None
            for row in page.rows:
                need(type(row) is dict and integer(row["id"]) and row["id"] > 0)
                rid = row["id"]
                need(rid not in seen and (mode == "recent" or rid > tail))
                seen.add(rid)
                tail = rid
                need(type(row["sku"]) is str and type(row["permalink"]) is str)
                if mode == "block":
                    need(rid in numbers(watch.item))
                if rid != watch.item:
                    need(
                        mode != "one"
                        and row["sku"] != watch.sku
                        and row["permalink"] != link
                    )
                    continue
                need(
                    row["sku"] == watch.sku
                    and row["permalink"] == link
                    and row["type"] == "simple"
                    and row["is_password_protected"] is False
                )
                html = footer(row["short_description"])
            if html is not None:
                return Lookup("found" if html else "empty", reads, html)
            if len(seen) == count:
                return Lookup("unseen", reads)
        return Lookup("partial", reads)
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
        return Lookup("hold", reads)
