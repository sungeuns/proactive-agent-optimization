"""One trusted shop, one person and one device per simultaneous watch group.

The host authenticates the approved component-filtering renderer. It supplies
a fresh public page, a separate private SQLite file per subscription, a clock
in Unix milliseconds and independent consent and guest-cart callbacks. Never
combine different users, devices or wake cycles. No notification sink.
"""

import sqlite3

from . import lantern_board_watch as agent
from . import lantern_islands as islands
from .lantern_cart import INVALID, integer, need


def wake_many(entries, page, *, clock, permitted, fetch, read_cart):
    """Yield one committed result per (db, watch) in order, as soon as ready.

    Only marked Islands registrations from a complete baseline can be used.
    permitted(watch, marked=True, digest=True, partial=True, shared=True) must
    explicitly authorize this mode and a fresh read_cart(watch, code). False
    revokes that watch. A pause counts toward the five-second group budget.
    A process stopping after commit can lose the handoff.
    """
    need(type(entries) is tuple and 1 <= len(entries) <= 100)
    dbs, items = set(), set()
    for entry in entries:
        need(type(entry) is tuple and len(entry) == 2)
        db, watch = entry
        agent._binding(watch, page, True, True)
        need(id(db) not in dbs and watch.item not in items)
        dbs.add(id(db))
        items.add(watch.item)

    start = last = clock()
    need(integer(start))
    attempted = False
    html = None

    def tick():
        nonlocal last
        need(last is not None)
        now = clock()
        if not integer(now) or not last <= now <= start + 5000:
            last = None
            raise ValueError("Unusable group clock")
        last = now
        return now

    def public(path):
        nonlocal attempted, html
        need(path == page.path())
        if not attempted:
            attempted = True
            # Verify the original response before retaining just the immutable
            # HTML string. A later caller cannot edit another watch's snapshot.
            html = page.body(*fetch(path))
        need(html is not None)
        return (
            page.merchant,
            path,
            True,
            {
                "id": page.page,
                "slug": page.slug,
                "link": page.link,
                "status": "publish",
                "content": {"protected": False, "rendered": html},
            },
        )

    for db, watch in entries:

        def allowed(marked, *, digest, partial, subject=watch):
            need(marked is True and digest is True and partial is True)
            return permitted(
                subject, marked=True, digest=True, partial=True, shared=True
            )

        def cart(code, subject=watch):
            return read_cart(subject, code)

        try:
            result = islands.wake(
                db,
                watch,
                page,
                marked=True,
                digest=True,
                clock=tick,
                permitted=allowed,
                fetch=public,
                read_cart=cart,
            )
        except (*INVALID, sqlite3.Error, OSError, OverflowError, RecursionError):
            result = ("retry", None)
        yield result
