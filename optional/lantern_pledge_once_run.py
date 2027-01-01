"""Evaluate one expressly allowed extra GET after seller nonparticipation."""

import sqlite3
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import lantern_pledge_once as once

from . import lantern_pledge_run as main
from .lantern_pledge_run import (
    b,
    d,
    e,
    guard,
    merchant,
    millis,
    r,
    require,
    s,
    scale,
    shop,
    wait,
    x,
)

PLAN = "research/lantern-pledge-once-plan.ko.md"
MODES = ("strict", "verified", "brief")
CASES = ("immediate", "prior", "post", "delay", "before_stop", "after_stop")


def sources():
    return main.sources() | {
        k: e.sha(k)
        for k in (
            PLAN,
            "tools/lantern_pledge_once.py",
            "optional/lantern_pledge_once_run.py",
        )
    }


def trial(ask, client, ids, page, displays, seen, index):
    kind = CASES[index]
    before = s.control(ask, client, "create", limit=2, members=s.CATALOG, seconds=30)
    code = before["code"]
    permit = merchant.permit(ask, client, code, False)
    start = millis()
    watches = s.watches(ids, start, s.DESC, guard.PRICE)
    owner = b.Grant(d.agent.Plan(page, watches, True, 1), "json", "first", 1)
    lines = s.lines(ids, 51, 52)
    earlier = d.guest(client, seen, lines, watches, before)[1]
    baseline = {"start": millis(), "reads": [], "checks": []}
    block = baseline

    def fetch(path):
        require(page.path() == path, "Wrong page")
        data = r.read(client, page)
        block["reads"].append(data)
        return s.raw(data, page)

    def consent(g):
        require(g == owner, "Wrong subscriber")
        block["checks"].append(millis())
        return True

    opts = {"permitted": consent, "fetch": fetch, "clock": millis}

    def change(limit):
        return s.control(ask, client, "edit", code=code, members=s.CATALOG, limit=limit)

    with TemporaryDirectory() as folder:
        path = Path(folder) / "only.db"
        with closing(sqlite3.connect(path)) as db:
            b.enroll(db, owner, **opts)
        block.update(status="enrolled", candidate=None, finish=millis())
        after = change(0)
        box = merchant.Basket(client, owner, lines, after)
        block = {"start": millis(), "reads": [], "checks": []}

        def quote(rows, c):
            require(c == code.lower() and rows == lines, "Changed basket")
            result, block["cart"], block["receipt"] = box.initial(
                seen, main.ref(index, "json_hold")
            )
            return result

        with closing(sqlite3.connect(path)) as db:
            status, item = b.wake(db, owner, read_cart=quote, **opts)
            require(
                status == "ready" and block["receipt"] is None,
                "Unexpected individual receipt",
            )
            block.update(status=status, candidate=item, finish=millis())
            mark = client.count
            block["repeat"], duplicate = b.wake(db, owner, read_cart=quote, **opts)
            require(duplicate is None and client.count == mark, "Duplicate quote")

        restore = change(2) if kind == "prior" else None
        stopped = millis() if kind == "before_stop" else None
        extra = {"checks": [], "read": None}

        def permitted():
            extra["checks"].append([millis(), stopped is None])
            return stopped is None

        def review():
            extra["read"] = box.check()
            return extra["read"]["result"]["totals"][-1]

        def refresh():
            with closing(sqlite3.connect(path)) as db:
                return once.refresh(
                    db,
                    owner,
                    candidate=item,
                    expected_code=code,
                    explicitly_unavailable=not permit["allow"]
                    and block["receipt"] is None,
                    permitted=permitted,
                    clock=millis,
                    read=review,
                )

        extra["status"], stamp = refresh()
        extra["stamp"] = stamp
        extra["finish"] = millis()
        mark = client.count, len(extra["checks"])
        extra["repeat"], no_stamp = refresh()
        require(
            no_stamp is None and (client.count, len(extra["checks"])) == mark,
            "Repeated refresh",
        )
    if kind == "after_stop":
        stopped = millis()
    if kind == "post":
        restore = change(2)
    if kind in ("post", "delay"):
        wait(stamp + 300)
    now = millis()

    def offer(limit):
        return (
            item
            if once.allow(
                consent=stopped is None,
                finished=stamp,
                now=now,
                until=item["until"],
                limit=limit,
            )
            else None
        )

    # The same completed read feeds two decisions. Strict has no receipt.
    decisions = {"strict": None, "verified": offer(None), "brief": offer(100)}
    closed = None

    def mark_closed():
        nonlocal closed
        closed = millis()

    with patch.object(main, "MODES", MODES):
        lanes = main.show(displays, decisions, after, mark_closed)
    actual = d.guest(client, seen, lines, watches, after)[1]
    private = box.check() if any(decisions.values()) else None
    opened = None
    if kind in ("immediate", "delay"):
        restore = change(2)
    if private:
        opened = box.check()
        opened["return"] = guard.reopen(
            permitted=stopped is None,
            same_cart=True,
            amount=opened["result"]["totals"][-1],
            cap=guard.PRICE,
        )
    drop = s.control(ask, client, "drop")
    print(kind, extra["status"], [v["ms"] for v in lanes.values()], flush=True)
    return {
        "kind": kind,
        "before": before,
        "permit": permit,
        "start": start,
        "earlier": earlier,
        "baseline": baseline,
        "after": after,
        "block": block,
        "restore": restore,
        "stopped": stopped,
        "extra": extra,
        "now": now,
        "lanes": lanes,
        "closed": closed,
        "actual": actual,
        "private": private,
        "opened": opened,
        "drop": drop,
    }


def measure():
    hashes = sources()
    with (
        patch.object(shop, "router", merchant.router),
        shop.shop() as (ask, versions, client, setup),
        patch.object(d.run, "MODES", MODES),
        d.run.desktops() as displays,
    ):
        ids = setup["ids"]
        pages = x.pages(ask, client)
        vary = s.control(ask, client, "vary")
        catalog = scale.catalog(client, ids)
        seen = set()
        rows = [
            trial(ask, client, ids, pages[2], displays, seen, i)
            for i in range(len(CASES))
        ]
        require(hashes == sources(), "Source drift")
        return {
            "writer": "pledge-once",
            "sources": hashes,
            "versions": versions,
            "setup": setup,
            "pages": [asdict(p) for p in pages],
            "vary": vary,
            "catalog": catalog,
            "rows": rows,
            "guests": len(seen),
            "requests": client.count,
            "orders": ask("orders")["count"],
        }


if __name__ == "__main__":
    e.prior.res.exp.clock.keep(measure())
