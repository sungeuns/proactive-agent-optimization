"""Run simultaneous private watches on one device for ONE person.

The trusted host supplies distinct local databases, a pinned page, due watches
and callbacks for this person only. No cross-user or cross-call response reuse.
Each watch retains its own permission checks, fresh guest cart and one-shot
state. A handoff can be lost if the process stops after a SQLite commit.
"""

import sqlite3

from . import lantern_board_watch as agent
from .lantern_cart import INVALID, integer, need


def wake_many(entries, page, *, clock, permitted, fetch, read_cart):
    """entries is a tuple of (SQLite connection, Subscription) pairs.

    Only complete marked digests. permitted(watch) must authorize this mode
    and the private cart. read_cart(watch, code) creates a new guest cart.
    The host consumes individual outcomes immediately at each yield. If it
    pauses for more than five seconds, remaining live checks must retry.
    """
    need(type(entries) is tuple and 1 <= len(entries) <= 100)
    seen = set()
    dbs = set()
    for entry in entries:
        need(type(entry) is tuple and len(entry) == 2)
        db, watch = entry
        agent._binding(watch, page, True, True)
        need(watch.item not in seen and id(db) not in dbs)
        seen.add(watch.item)
        dbs.add(id(db))
    began = last = clock()
    need(integer(began))
    attempted = False
    response = None

    def tick():
        nonlocal last
        now = clock()
        need(integer(now) and last <= now <= began + 5000)
        last = now
        return now

    def public(path):
        nonlocal attempted, response
        need(path == page.path())
        if not attempted:
            attempted = True
            merchant, url, fresh, data = fetch(path)
            page.body(merchant, url, fresh, data)
            need(url == path)
            response = (
                merchant,
                url,
                fresh,
                {**data, "content": dict(data["content"])},
            )
        need(response is not None)
        return response

    for db, watch in entries:

        def allowed(marked, *, digest, subject=watch):
            need(marked is True and digest is True)
            return permitted(subject)

        def cart(code, subject=watch):
            return read_cart(subject, code)

        try:
            result = agent.wake(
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
