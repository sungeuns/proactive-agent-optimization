"""Three real page reads with separate grants and guests. Isolated desktops only."""

import sqlite3
import time
from contextlib import closing
from copy import deepcopy
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import lantern_flock as agent

from . import lantern_flock_run as f
from .lantern_flock_run import e, millis, r, require, shop, x
from .lantern_islands_run import run

PLAN = "research/lantern-flock-choice-plan.ko.md"
MODES = ("plain", "marked", "live")
KINDS = (
    "first",
    "reverse",
    "last",
    "skip",
    "prior",
    "cap",
    "same",
    "none",
    "withdraw",
    "during",
)
POSITIVE = KINDS[:6]


def sources():
    return f.sources() | {
        k: e.sha(k)
        for k in (
            PLAN,
            "tools/lantern_flock.py",
            "optional/lantern_flock_choice_run.py",
        )
    }


def scope(kind, ids):
    watched = ids[50:150]
    before = watched if kind == "same" else watched[-1:] if kind == "prior" else []
    after = [] if kind == "none" else watched[:1] if kind == "last" else watched
    return [ids[0], *before], [ids[0], *after]


def expected(kind):
    return {
        "first": 150,
        "reverse": 51,
        "last": 51,
        "prior": 149,
        "skip": 148,
        "cap": 149,
    }.get(kind)


def budget(kind):
    return 3 if kind == "skip" else 1


def make_plan(kind, mode, pairs, page, start):
    subjects = f.subjects(pairs, start, start + 60000)
    if kind != "reverse":
        subjects = subjects[::-1]
    k = {"skip": 2, "cap": 1}.get(kind, 0)
    watches = tuple(
        replace(w, ceiling=94199) if i < k else w for i, w in enumerate(subjects)
    )
    return agent.Plan(page, watches, mode != "plain", budget(kind))


def form(ids, rows, mode):
    return e.base.forms(e.body(ids, rows, None, 1))[mode != "plain"]


def show(displays, arms, sku, offer):
    screens, blank = displays
    end = offer["end"] * 1000
    code = offer["code"]
    active = {}
    traces = {k: [] for k in MODES}
    lanes = {
        k: {"send": None, "ms": 0, "first": None, "different": False} for k in MODES
    }
    for k, panel in screens.items():
        require(panel.snapshot() == blank[k], "Stale display")
        arm = arms[k]
        value = arm["candidate"]
        if value:
            require(
                arm["status"] == "ready"
                and value == {"sku": sku, "coupon": code, "krw": 94200, "until": end},
                "Wrong winner",
            )
            with (
                patch.object(run, "SKU", value["sku"]),
                patch.dict(
                    run.native.PANEL,
                    {"actual": run.badge(value["coupon"], value["krw"])},
                ),
            ):
                now = millis()
                if now + 600 <= end:
                    lanes[k]["send"] = now
                    active[k] = panel.send("actual", min(3000, end - now))
    stop = min(millis() + 690, end)
    while millis() < stop:
        for k, panel in screens.items():
            pixel = panel.snapshot()
            if k in active:
                traces[k].append((millis(), pixel))
            else:
                require(pixel == blank[k], "Unexpected display")
        time.sleep(0.006)
    for k, notice in active.items():
        screens[k].close(notice)
    time.sleep(0.09)
    require(
        all(panel.snapshot() == blank[k] for k, panel in screens.items()), "Not cleared"
    )
    if active:
        with patch.object(run, "SKU", sku):
            gold = run.calibrate(*displays, code)
        # Product text must be distinguishable, in addition to code and amount.
        with (
            patch.object(run, "SKU", "TEA-151"),
            patch.dict(run.native.PANEL, {"foil": run.badge(code, 94200)}),
        ):
            for k, p in screens.items():
                ticket = p.send("foil")
                pixel = p.stable(blank[k])
                require(pixel != gold[k], "Indistinguishable product")
                p.close(ticket)
                require(p.stable(pixel) == blank[k], "Foil remained visible")
        for k in active:
            lanes[k]["first"], lanes[k]["ms"] = run.longest(traces[k], gold[k], end)
            lanes[k]["different"] = any(
                v not in (gold[k], blank[k]) for _, v in traces[k]
            )
    return lanes


def trial(ask, client, ids, pairs, pages, displays, seen, kind):
    static, _, live = pages
    before, after = scope(kind, ids)
    order = MODES if KINDS.index(kind) % 2 == 0 else MODES[::-1]
    initial = e.post(ask, client, lists=[before], denied=False)
    offer = initial["rows"][0]
    approved = x.approve(ask, client, initial)
    build = x.command(ask, client, "build")
    baseline = {}
    arms = {}
    start = millis()
    plans = {}
    dbs = {}

    def phase(log, mode, rows):
        log["save"] = (
            None
            if mode == "live"
            else x.command(ask, client, "static", html=form(ids, rows, mode))
        )
        log["reads"] = []

        def fetch(path):
            page = plans[mode].page
            require(not log["reads"] and path == page.path(), "Unexpected page")
            reply = r.read(client, page)
            log["reads"].append(reply)
            data = deepcopy(reply["data"])
            if mode != "live":
                html = data["content"]["rendered"]
                require(html.endswith("\n"), "WordPress newline")
                data["content"]["rendered"] = html[:-1]
            return page.merchant, path, True, data

        return fetch

    def quote(w, code):
        require(code == offer["code"].lower(), "Wrong coupon")
        return f.guest(client, w, code, offer["end"], seen)

    with TemporaryDirectory() as folder:
        for k in order:
            plans[k] = make_plan(kind, k, pairs, live if k == "live" else static, start)
            dbs[k] = Path(folder) / (k + ".db")
            rec = baseline[k] = {}
            fetch = phase(rec, k, initial)
            with closing(sqlite3.connect(dbs[k])) as db:
                agent.enroll(
                    db,
                    plans[k],
                    clock=millis,
                    permitted=lambda p: p in plans.values(),
                    fetch=fetch,
                )
            rec["closed"] = millis()
        subjects = f.subjects(pairs, start, start + 60000)
        win = expected(kind)
        test = subjects[(win or 150) - 51]
        ref = quote(test, offer["code"].lower())[1]
        require(bool(ref["amounts"]) == (kind == "same"), "Enrollment cart")
        current = e.post(ask, client, lists=[after], denied=False, prior=offer["code"])
        truth = quote(test, offer["code"].lower())[1]
        require(bool(truth["amounts"]) == (kind != "none"), "Control cart")

        def check(k):
            log = {"carts": []}
            fetch = phase(log, k, current)

            def cart(w, code):
                require(len(log["carts"]) < budget(kind), "Exceeded consent")
                answer, cost = quote(w, code)
                log["carts"].append(cost)
                return answer

            def allow(plan):
                return (
                    plan == plans[k]
                    and kind != "withdraw"
                    and (kind != "during" or not log["carts"])
                )

            log["start"] = millis()
            with closing(sqlite3.connect(dbs[k])) as db:
                log["status"], log["candidate"] = agent.wake(
                    db,
                    plans[k],
                    clock=millis,
                    permitted=allow,
                    fetch=fetch,
                    read_cart=cart,
                )
                [(log["state"], log["used"])] = db.execute(
                    "select state,used from ranked"
                )
            log["finish"] = millis()
            log["repeat"] = None
            if log["state"] != "active":
                prior = client.count
                with closing(sqlite3.connect(dbs[k])) as db:
                    log["repeat"] = list(
                        agent.wake(
                            db,
                            plans[k],
                            clock=millis,
                            permitted=allow,
                            fetch=fetch,
                            read_cart=cart,
                        )
                    )
                require(
                    log["repeat"] == [log["state"], None] and client.count == prior,
                    "Reopened request",
                )
            log["closed"] = millis()
            return log

        for k in order:
            arms[k] = check(k)
        lanes = show(displays, arms, test.sku, offer)
    print(
        kind,
        [(k, arms[k]["status"], len(arms[k]["carts"]), lanes[k]["ms"]) for k in order],
        flush=True,
    )
    return {
        "kind": kind,
        "order": list(order),
        "initial": initial,
        "approved": approved,
        "build": build,
        "start": start,
        "baseline": baseline,
        "reference": ref,
        "current": current,
        "truth": truth,
        "arms": arms,
        "lanes": lanes,
        "closed": millis(),
    }


def measure():
    hashes = sources()
    with (
        patch.object(shop, "router", x.router),
        shop.shop() as (ask, versions, client, setup),
        patch.object(run, "MODES", MODES),
        run.desktops() as displays,
    ):
        ids = setup["ids"]
        pages = x.pages(ask, client)
        items = f.catalog(client, ids)
        seen = set()
        rows = [
            trial(ask, client, ids, items["pairs"], pages, displays, seen, kind)
            for kind in KINDS
        ]
        require(hashes == sources(), "Source drift")
        return {
            "writer": "flock-choice",
            "versions": versions,
            "setup": setup,
            "pages": [asdict(p) for p in pages],
            "catalog": items,
            "sources": hashes,
            "requests": client.count,
            "guests": len(seen),
            "orders": ask("orders")["count"],
            "rows": rows,
        }


if __name__ == "__main__":
    e.prior.res.exp.clock.keep(measure())
