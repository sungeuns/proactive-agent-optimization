"""Plan a public WooCommerce poll and match one saved simple item locally.

No network or store credentials. The host attests freshness, merchant identity,
permission and the request's actual path. A matching announcement is not a quote.
"""

from dataclasses import dataclass
from datetime import datetime, timezone

from . import lantern_bulletin as b
from .lantern_bulletin_agent import Subscription, fragment
from .lantern_cart import integer, need

FIELDS = "id,sku,permalink,type,short_description,is_password_protected"
BASE = "/wc/store/v1/products?per_page=100&orderby=id&order=asc&_fields=" + FIELDS


def path(previous_ms):
    """Previous successful request's START time, UTC milliseconds. Overlap 1 s."""
    need(integer(previous_ms) and 1000000000000 <= previous_ms < 10000000000000)
    stamp = datetime.fromtimestamp(previous_ms // 1000 - 1, timezone.utc)
    return (
        BASE
        + "&after="
        + stamp.strftime("%Y-%m-%dT%H:%M:%SZ")
        + "&date_column=modified"
    )


@dataclass(frozen=True)
class Page:
    merchant: str
    path: str
    fresh: bool
    total: int
    rows: list


@dataclass(frozen=True)
class Poll:
    state: str
    cursor: int
    html: str | None = None


def select(page, watch, link, request):
    """Never follow a returned URL. Compare to the previously verified permalink."""
    need(type(page) is Page and type(watch) is Subscription)
    need(
        page.merchant == watch.merchant and page.path == request and page.fresh is True
    )
    need(type(link) is str and 0 < len(link) <= 2048)
    need(
        integer(page.total)
        and type(page.rows) is list
        and page.total == len(page.rows) < 100
    )
    chosen = None
    seen = set()
    for item in page.rows:
        need(
            type(item) is dict
            and integer(item["id"])
            and item["id"] > 0
            and item["id"] not in seen
        )
        seen.add(item["id"])
        need(type(item["sku"]) is str and type(item["permalink"]) is str)
        if item["id"] != watch.item:
            need(item["sku"] != watch.sku and item["permalink"] != link)
            continue
        need(
            item["sku"] == watch.sku
            and item["permalink"] == link
            and item["type"] == "simple"
        )
        need(item["is_password_protected"] is False)
        chosen = item["short_description"]
        need(type(chosen) is str and len(chosen) <= 4096)
    return chosen


def poll(watch, link, previous_ms, *, clock, permitted, fetch):
    """Read once. Keep the old cursor on uncertainty, never retry with customer IDs.

    Commit a returned cursor only after handling the corresponding result. The
    host must also bound wire bytes, use an approved origin and reject stale,
    partial or redirected responses before constructing a Page.
    """
    try:
        need(type(watch) is Subscription)
        watch.watch("pending", (watch.until + 999) // 1000)
        query = path(previous_ms)
        need(type(link) is str and 0 < len(link) <= 2048)
        need(permitted() is True)
        start = clock()
        need(
            integer(start) and watch.start <= previous_ms <= start <= watch.until - 600
        )
        page = fetch(query)
        need(permitted() is True)
        html = select(page, watch, link, query)
        finish = clock()
        need(
            integer(finish) and start <= finish <= min(watch.until - 600, start + 5000)
        )
        if html is None:
            return Poll("unchanged", start)
        if not html:
            return Poll("empty", start)
        return Poll("notice", start, html)
    except (
        ValueError,
        KeyError,
        IndexError,
        OverflowError,
        AttributeError,
        TypeError,
        OSError,
        RecursionError,
    ):
        return Poll("retry", previous_ms)


def candidate(result, watch, *, now, permitted):
    """Return a marker candidate only. Suppress repeats with a host-local key."""
    try:
        need(
            type(watch) is Subscription
            and type(result) is Poll
            and result.state == "notice"
        )
        watch.watch("pending", (watch.until + 999) // 1000)
        need(permitted is True and integer(now) and integer(result.cursor))
        need(
            watch.start
            <= result.cursor
            <= now
            <= min(result.cursor + 5000, watch.until - 600)
        )
        notice = b.parse(fragment(result.html), watch.sku)
        need(notice.source == "marker" and now + 600 <= notice.end * 1000)
        return notice.selected
    except (
        ValueError,
        KeyError,
        TypeError,
        OverflowError,
        RecursionError,
        AttributeError,
    ):
        return None
