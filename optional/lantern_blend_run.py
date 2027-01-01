"""Matched alert trials with 20 flavors, ordered quantities and one private quote."""

import sqlite3
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import lantern_blend_scale_run as scale
from .lantern_blend_scale_run import b, d, e, millis, r, require, s, shop, x

PLAN = "research/lantern-blend-plan.ko.md"
MODES = ("scope", "html", "json", "live", "data")
A = s.CATALOG
U = (A[:1], 2)
M = (A[:2], 2)
ALL = (A, 0)
CAP = (A, 2)
CASES = (
    ("add2", U, M, 310000, "first"),
    ("add5", (A[:1], 0), (A[:5], 0), 298000, "first"),
    ("add20", U, CAP, 302700, "first"),
    ("addwide", ((70,), 0), ALL, 300000, "first"),
    ("unlock2", M, (A[:2], 0), 297700, "first"),
    ("unlock6", (A[:6], 2), (A[:6], 0), 298600, "first"),
    ("unlock20", CAP, ALL, 297700, "first"),
    ("swap", ((69, 70), 0), ((51, 70), 0), 299500, "first"),
    ("prefer2", M, (A[:2], 0), 302700, "better"),
    ("prefer20", CAP, ALL, 302700, "better"),
    ("extend", M, CAP, 310000, "better"),
    ("both", M, ALL, 302700, "better"),
    ("flat", U, U, 310000, "first"),
    ("lower", CAP, M, 310000, "better"),
    ("prior", M, CAP, 310000, "first"),
    ("over", (A[:1], 0), ALL, 297699, "first"),
    ("withdraw", U, ALL, 297700, "first"),
    ("during", U, ALL, 297700, "first"),
    ("revert", U, ALL, 297700, "first"),
)


def sources():
    return scale.sources() | {
        k: e.sha(k) for k in (PLAN, "optional/lantern_blend_run.py")
    }


def destination(k):
    return {"live": (1, "html"), "data": (2, "json")}.get(k, (0, k))


def probe(order, cond, budget):
    eligible = s.reference(order, *cond, budget)
    members, _ = cond
    i, j = (
        eligible[1:3]
        if eligible
        else (members[0], members[1] if len(members) > 1 else 52)
    )
    return i, j


def trial(ask, client, ids, pages, displays, seen, pos):
    kind, old, new, budget, event = CASES[pos]
    offset = pos % 5
    order = MODES[offset:] + MODES[:offset]
    before = s.control(ask, client, "create", members=old[0], limit=old[1], seconds=30)
    code = before["code"]

    def set_rule(cond):
        return s.control(ask, client, "edit", code=code, members=cond[0], limit=cond[1])

    start = millis()
    options = s.watches(ids, start, s.DESC, budget)

    def reference(cond):
        lines = s.lines(ids, *probe(s.DESC, cond, budget))
        return d.guest(client, seen, lines, options, before)[1]

    def phase(k, stage, source):
        idx, mode = destination(k)
        page = pages[idx]
        plan = d.agent.Plan(page, options, mode == "json", 1)
        grant = b.Grant(plan, mode, event, 2)
        path = Path(folder) / (k + ".db")
        log = {"reads": [], "carts": [], "saves": [], "consent": []}

        def publish(src):
            if idx == 0:
                log["saves"].append(s.publish(ask, client, src, mode))

        def fetch(path):
            require(path == page.path() and len(log["reads"]) < 2, "Bad request")
            entry = r.read(client, page)
            log["reads"].append(entry)
            return s.raw(entry, page)

        def quote(lines, c):
            require(
                stage == 2
                and not log["carts"]
                and c == code.lower()
                and sorted(n for _, _, n in lines) == [1, 2]
                and all(
                    (i, sku) in [(w.item, w.sku) for w in options]
                    for i, sku, _ in lines
                ),
                "Unauthorized cart",
            )
            reply, receipt = d.guest(client, seen, lines, options, before)
            log["carts"].append(receipt)
            if kind == "revert":
                log["change"] = set_rule(CAP)
                publish(log["change"])
            return reply

        def permitted(g):
            require(g == grant, "Rebound grant")
            ok = stage != 2 or (
                kind != "withdraw" and not (kind == "during" and log["carts"])
            )
            log["consent"].append(ok)
            return ok

        if stage != 3:
            publish(source)
        cfg = {"clock": millis, "permitted": permitted, "fetch": fetch}
        log["start"] = millis()
        with closing(sqlite3.connect(path)) as db:
            if stage == 0:
                b.enroll(db, grant, **cfg)
                status, candidate = "enrolled", None
            else:
                status, candidate = b.wake(db, grant, read_cart=quote, **cfg)
            [row] = db.execute(
                "SELECT baseline IS NOT NULL,used,last,state FROM ranked"
            )
        log.update(status=status, candidate=candidate, state=list(row), finish=millis())
        return log

    with TemporaryDirectory() as folder:
        baseline = {k: phase(k, 0, before) for k in order}
        initial = reference(old)
        quiet = {k: phase(k, 1, before) for k in order}
        after = set_rule(new)
        actual = reference(new)
        restored = []
        arms = {}
        for n, k in enumerate(order):
            if kind == "revert" and n:
                restored.append(set_rule(new))
            arms[k] = phase(k, 2, after)
        final = reference(CAP) if kind == "revert" else None
        winner = s.reference(s.DESC, *new, budget)
        sku = total = without = None
        if winner:
            _, i, j, without, total = winner
            sku = d.t.caption(s.lines(ids, i, j))

        def badge(c, n):
            return (
                f"{d.run.SKU}   ·   {c}",
                f"배송 포함  쿠폰 없이 {without:,}원  ·  적용 {n:,}원",
            )

        with patch.object(d.run, "TARGET", total), patch.object(d.run, "badge", badge):
            lanes = d.show(displays, arms, sku, before, total, without)
        closed = millis()
        count = client.count
        repeat = {k: phase(k, 3, None) for k in order}
        require(client.count == count, "Duplicate I/O")
    drop = s.control(ask, client, "drop")
    print(
        pos + 1,
        kind,
        [(k, arms[k]["status"], lanes[k]["ms"]) for k in order],
        flush=True,
    )
    return {
        "kind": kind,
        "order": list(order),
        "before": before,
        "start": start,
        "baseline": baseline,
        "initial": initial,
        "quiet": quiet,
        "after": after,
        "actual": actual,
        "arms": arms,
        "restored": restored,
        "final": final,
        "lanes": lanes,
        "closed": closed,
        "repeat": repeat,
        "drop": drop,
    }


def measure():
    hashes = sources()
    with (
        patch.object(shop, "router", s.router),
        shop.shop() as (ask, versions, client, setup),
        patch.object(d, "MODES", MODES),
        patch.object(d.run, "MODES", MODES),
        d.run.desktops() as displays,
    ):
        ids = setup["ids"]
        pages = x.pages(ask, client)
        vary = s.control(ask, client, "vary")
        public = scale.catalog(client, ids)
        seen = set()
        rows = [
            trial(ask, client, ids, pages, displays, seen, i) for i in range(len(CASES))
        ]
        require(hashes == sources(), "Source drift")
        return {
            "writer": "blend",
            "versions": versions,
            "setup": setup,
            "pages": [asdict(pg) for pg in pages],
            "vary": vary,
            "catalog": public,
            "sources": hashes,
            "rows": rows,
            "guests": len(seen),
            "requests": client.count,
            "orders": ask("orders")["count"],
        }


if __name__ == "__main__":
    e.prior.res.exp.clock.keep(measure())
