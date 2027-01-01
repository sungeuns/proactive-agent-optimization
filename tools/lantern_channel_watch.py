"""One-writer SQLite example for a private watch and a host-controlled cart.

Only synthetic data in the example. No live network, background scheduler or
notification sink. The caller controls one database per user, and must supply
the same verified, immutable binding on each wake, including after restart.
"""

import re
from dataclasses import replace

from . import lantern_channel as c
from .lantern_bulletin_agent import check
from .lantern_cart import integer, need


def footer(html):
    """WC can omit a final p end after a small footer with one inline code.

    No new tags, attributes or escaping rules. The caller still parses the
    whole normalized fragment and rejects malformed or unsupported content.
    """
    need(type(html) is str and len(html) <= 4096)
    return re.sub(
        r"(<p><small>[^<>]*<span>[A-Z]{4}[0-9]{4}</span>[^<>]*</small>)(?=</(?:section|article|div|aside)>)",
        r"\1</p>",
        html,
    )


def enroll(db, watch, link, previous_ms):
    """Bind an already approved public snapshot. Do not reuse another watch's DB."""
    need(type(watch) is c.Subscription)
    watch.watch("pending", (watch.until + 999) // 1000)
    c.path(previous_ms)
    need(
        watch.start <= previous_ms < watch.until
        and type(link) is str
        and 0 < len(link) <= 2048
    )
    need(not db.in_transaction)
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE channel(merchant TEXT, item INTEGER, sku TEXT, link TEXT, started INTEGER, expires INTEGER, last INTEGER)"
        )
        db.execute("CREATE TABLE offered(code TEXT PRIMARY KEY)")
        db.execute(
            "INSERT INTO channel VALUES(?,?,?,?,?,?,?)",
            (
                watch.merchant,
                watch.item,
                watch.sku,
                link,
                watch.start,
                watch.until,
                previous_ms,
            ),
        )


def wake(db, watch, *, clock, permitted, fetch, read_cart):
    """One serial wake. Return a checked candidate at most once per public code.

    An uncertain cart result is retried on a later wake. Keep the old checkpoint
    then. A returned candidate may still be lost before the host can display it.
    """
    need(type(watch) is c.Subscription and not db.in_transaction)
    with db:
        db.execute("BEGIN IMMEDIATE")
        [(merchant, item, sku, link, start, until, last)] = db.execute(
            "SELECT * FROM channel"
        ).fetchall()
        need(
            (merchant, item, sku, start, until)
            == (watch.merchant, watch.item, watch.sku, watch.start, watch.until)
        )
        result = c.poll(
            watch, link, last, clock=clock, permitted=permitted, fetch=fetch
        )
        if result.state == "retry":
            return "retry", None
        state = result.state
        ready = None
        if state == "notice":
            result = replace(result, html=footer(result.html))
            if permitted() is not True:
                return "retry", None
            now = clock()
            if not integer(now) or not result.cursor <= now <= min(
                result.cursor + 5000, watch.until - 600
            ):
                return "retry", None
            code = c.candidate(result, watch, now=now, permitted=True)
            if code is None:
                # Unrelated copy should not trap the cursor on an old interval.
                state = "no_candidate"
            elif db.execute("SELECT 1 FROM offered WHERE code=?", (code,)).fetchone():
                state = "repeat"
            else:
                # Bound the entire public read plus guest quote, even if the
                # host's clock goes back or permission changes mid-flight.
                def guarded():
                    now = clock()
                    need(integer(now) and result.cursor <= now <= result.cursor + 5000)
                    return now

                ready = check(
                    watch,
                    clock=guarded,
                    permitted=permitted,
                    read_notice=lambda: (merchant, result.html),
                    read_cart=read_cart,
                )
                if ready is None:
                    return "unconfirmed", None
                need(ready["coupon"] == code)
                db.execute("INSERT INTO offered VALUES(?)", (code,))
                state = "ready"
        db.execute("UPDATE channel SET last=?", (result.cursor,))
    return state, ready
