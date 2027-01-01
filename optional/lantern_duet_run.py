"""Paired, timed basket composition trials on a disposable WooCommerce installation."""

import sqlite3
import time
from contextlib import closing
from copy import deepcopy
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import lantern_duet as t
from tools.lantern_duet_cart import inspect_cart, pair

from . import lantern_tide_run as prior
from .lantern_duet_shop import PHP, batch, issue, router
from .lantern_tide_run import agent, e, millis, r, require, run, shop, x

PLAN = "research/lantern-duet-plan.ko.md"
MODES = t.MODES
RULES = (("pool", 2), ("same", 0), ("pool", 0), ("same", 2))
LISTS = {
    "pair": (("AB", 200000), ("AA", 200000), ("BB", 200000)),
    "triple": (("ABB", 303000), ("BBB", 303000), ("AAA", 303000)),
    "cap": (("AAA", 300000), ("BBB", 303000)),
    "both": (("AAB", 300000), ("AAA", 303000), ("BBB", 303000)),
    "one": (("A", 110000),),
    "mixed": (("AB", 200000),),
    "over": (("AAA", 300000), ("BBB", 300000)),
}
CONTROLS = (
    ("one", "pool", 0),
    ("mixed", "same", 0),
    ("over", "pool", 2),
    ("none", "pool", 0),
    ("prior", "pool", 2),
    ("withdraw", "pool", 0),
    ("during", "pool", 2),
    ("race", "pool", 0),
)
CASES = (
    tuple(
        (k, *RULES[(n + i) % 4])
        for n in range(4)
        for i, k in enumerate(("pair", "triple", "cap", "both"))
    )
    + CONTROLS
)


def sources():
    return prior.sources() | {
        s: e.sha(s)
        for s in (
            PLAN,
            PHP,
            "tools/lantern_duet_cart.py",
            "tools/lantern_duet.py",
            "optional/lantern_duet_run.py",
            "optional/lantern_duet_shop.py",
            "optional/woo/turns_batch.php",
        )
    }


def choices(kind):
    return tuple(
        t.Basket((s.count("A"), s.count("B")), limit)
        for s, limit in LISTS.get(kind, LISTS["pair"])
    )


def watches(ids, start):
    return tuple(
        replace(
            e.base.watch_for(
                {"id": ids[i - 1], "sku": f"TEA-{i}"}, start, {"kind": "add"}
            ),
            ceiling=500000,
        )
        for i in (51, 52)
    )


def guest(client, seen, lines, options, offer):
    code = offer["code"]
    w = next(w for w in options if w.item == lines[0][0])
    policy = w.watch(code, offer["end"])
    before, after, log = batch(client, seen, lines, code)
    if after is None:
        require(log["error"] == "woocommerce_rest_cart_coupon_error", "Unknown failure")
        a = inspect_cart(policy, lines, before, applied=False)
        b = None
    else:
        a, b = pair(policy, lines, before, after)
    log.update(before=a, after=b)
    return (w.merchant, True, before, after), log


def matrix(ask, client, ids, seen, rule):
    scope, limit = rule
    create = issue(ask, client, "create", scope=scope, limit=limit)
    offer = issue(ask, client, "expand", code=create["code"])
    options = watches(ids, millis())
    bills = []
    for n in range(1, 5):
        for a in range(n + 1):
            lines = tuple(
                (w.item, w.sku, q)
                for w, q in zip(options, (a, n - a), strict=True)
                if q
            )
            _, bill = guest(client, seen, lines, options, offer)
            bills.append(bill)
            hit = n >= 2 and (scope == "pool" or a in (0, n))
            actual = bill["after"]
            require(
                bool(actual) == hit
                and (not hit or actual["totals"][1] == min(n, limit or n) * 5000),
                "Unexpected matrix",
            )
    print("matrix", scope, limit, len(bills), flush=True)
    return {"create": create, "offer": offer, "bills": bills}


def show(displays, arms, sku, offer, total, without):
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
                and value
                == {
                    "sku": sku,
                    "coupon": code,
                    "krw": total,
                    "without": without,
                    "until": end,
                },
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
        for foil in (sku.replace("TEA-", "PEA-", 1), sku[:-1] + str(int(sku[-1]) + 1)):
            check_foil(screens, blank, foil, code, total, gold)
        for k in active:
            lanes[k]["first"], lanes[k]["ms"] = run.longest(traces[k], gold[k], end)
            lanes[k]["different"] = any(
                v not in (gold[k], blank[k]) for _, v in traces[k]
            )
            lanes[k]["samples"] = [
                [ms, "ok" if v == gold[k] else "blank" if v == blank[k] else "other"]
                for ms, v in traces[k]
            ]
    return lanes


def check_foil(screens, blank, foil, code, total, gold):
    with (
        patch.object(run, "SKU", foil),
        patch.dict(run.native.PANEL, {"foil": run.badge(code, total)}),
    ):
        for k, p in screens.items():
            ticket = p.send("foil")
            pixel = p.stable(blank[k])
            require(pixel != gold[k], "Indistinguishable product")
            p.close(ticket)
            require(p.stable(pixel) == blank[k], "Foil remained visible")


def trial(ask, client, ids, page, displays, seen, pos):
    kind, scope, limit = CASES[pos]
    create = issue(ask, client, "create", scope=scope, limit=limit)
    code = create["code"]
    before = (
        issue(ask, client, "expand", code=code)
        if kind == "prior"
        else issue(ask, client, "audit", code=code)
    )
    start = millis()
    options = watches(ids, start)
    baskets = choices(kind)
    plan = agent.Plan(page, options, False, 1)
    lines = [b.lines(plan) for b in baskets]
    j = (pos % 4 + pos // 4) % 4
    order = MODES[j:] + MODES[:j]
    if pos // 4 % 2:
        order = order[::-1]

    def quote(v):
        require(v in lines, "Unapproved substitution or quantity")
        return guest(client, seen, v, options, create)

    def phase(k, a, returning):
        request = t.Request(agent.Plan(page, options, k == "json", 1), k, baskets)
        log = {"saves": [], "reads": [], "carts": []}

        def publish(z):
            html = t.render(t.terms(z, k), k, public=True)
            log["saves"].append(x.command(ask, client, "static", html=html))

        publish(a)

        def fetch(path):
            require(path == page.path() and len(log["reads"]) < 2, "Unplanned read")
            entry = r.read(client, page)
            log["reads"].append(entry)
            data = deepcopy(entry["data"])
            raw = data["content"]["rendered"]
            require(raw.endswith("\n"), "Unexpected WordPress formatting")
            data["content"]["rendered"] = raw[:-1]
            return page.merchant, path, True, data

        def cart(w, c):
            require(c == code.lower() and not log["carts"], "Unplanned guest")
            output, cost = quote(w)
            log["carts"].append(cost)
            if kind == "race":
                log["change"] = issue(ask, client, "change", code=code)
                publish(log["change"])
            return output

        def permitted(v):
            require(request == v, "Mismatched grant")
            return not returning or (
                kind != "withdraw" and not (kind == "during" and log["carts"])
            )

        cfg = {"clock": millis, "fetch": fetch, "permitted": permitted}
        path = Path(folder) / (k + ".sqlite")
        log["start"] = millis()
        with closing(sqlite3.connect(path)) as db:
            if returning:
                log["status"], log["candidate"] = t.wake(
                    db, request, read_cart=cart, **cfg
                )
            else:
                t.enroll(db, request, **cfg)
        log["finish"] = millis()
        if returning:
            count = client.count
            with closing(sqlite3.connect(path)) as db:
                log["repeat"] = list(t.wake(db, request, read_cart=cart, **cfg))
            require(
                client.count == count
                and log["repeat"][0] in ("revoked", "closed", "spent")
                and log["repeat"][1] is None,
                "Repeat",
            )
        return log

    with TemporaryDirectory() as folder:
        baseline = {k: phase(k, before, False) for k in order}

        ref = quote(lines[0])[1]
        after = issue(
            ask, client, "audit" if kind in ("none", "prior") else "expand", code=code
        )
        truth = [quote(v)[1] for v in lines]
        arms = {}
        restored = []
        for idx, k in enumerate(order):
            if kind == "race" and idx > 0:
                current = issue(ask, client, "change", code=code)
                require(current["scope"] == scope, "Did not restore policy")
                restored.append(current)
            else:
                current = after
            arms[k] = phase(k, current, True)
        final = [quote(v)[1] for v in lines] if kind == "race" else []
        # Inspect wrong displays by calibrating the original (pre-change) answer.
        winner = next(
            (
                (t.caption(v), d["after"]["totals"][3], d["before"]["totals"][3])
                for v, d, b in zip(lines, truth, baskets, strict=True)
                if d["after"] and d["after"]["totals"][3] <= b.ceiling
            ),
            (None, None, None),
        )
        sku, total, without = winner

        def badge(c, n):
            return (
                f"{run.SKU}   ·   {c}",
                f"배송 포함  쿠폰 없이 {without:,}원  ·  적용 {n:,}원",
            )

        with patch.object(run, "TARGET", total), patch.object(run, "badge", badge):
            lanes = show(displays, arms, sku, create, total, without)
    print(
        pos + 1,
        kind,
        scope,
        limit,
        [(k, arms[k]["status"], lanes[k]["ms"], lanes[k]["different"]) for k in order],
        flush=True,
    )
    return {
        "kind": kind,
        "scope": scope,
        "limit": limit,
        "order": list(order),
        "create": create,
        "before": before,
        "start": start,
        "baseline": baseline,
        "reference": ref,
        "after": after,
        "truth": truth,
        "arms": arms,
        "restored": restored,
        "final": final,
        "lanes": lanes,
        "closed": millis(),
    }


def measure():
    hashes = sources()
    with (
        patch.object(shop, "router", router),
        shop.shop() as (ask, versions, client, setup),
        patch.object(run, "MODES", MODES),
        run.desktops() as displays,
    ):
        ids = setup["ids"]
        page = x.pages(ask, client)[0]
        data, log = shop.s.fetch(client, shop.s.path(ids[50:52]))
        pairs = [[w["id"], w["sku"]] for w in data]
        require(
            pairs == [[ids[j], f"TEA-{j + 1}"] for j in range(50, 52)],
            "Wrong public products",
        )
        seen = set()
        grid = [matrix(ask, client, ids, seen, g) for g in RULES]
        rows = [
            trial(ask, client, ids, page, displays, seen, i) for i in range(len(CASES))
        ]
        require(hashes == sources(), "Changed sources")
        return {
            "writer": "duet",
            "versions": versions,
            "setup": setup,
            "sources": hashes,
            "page": asdict(page),
            "catalog": {**log, "pairs": pairs},
            "grid": grid,
            "requests": client.count,
            "guests": len(seen),
            "orders": ask("orders")["count"],
            "rows": rows,
        }


if __name__ == "__main__":
    e.prior.res.exp.clock.keep(measure())
