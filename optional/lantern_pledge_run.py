"""Matched coupon-format and cart-term experiment on an isolated WooCommerce shop."""

import sqlite3
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic_ns, sleep
from unittest.mock import patch

from tools import lantern_pledge as guard

from . import lantern_pledge_shop as merchant
from .lantern_blend_run import b, d, e, millis, r, require, s, scale, shop, x

MODES = ("html", "json", "html_hold", "json_hold")
CASES = ("stable", "cut1", "cut2", "expired", "denied", "changed", "withdrawn")
PLAN = "research/lantern-pledge-plan.ko.md"


def sources():
    return scale.sources() | {
        name: e.sha(name)
        for name in (
            PLAN,
            merchant.PHP,
            "tools/lantern_pledge.py",
            "optional/lantern_pledge_shop.py",
            "optional/lantern_pledge_run.py",
        )
    }


def ref(i, k):
    return f"P{i * 10 + MODES.index(k):05}" if k.endswith("_hold") else None


def wait(limit):
    while (delta := limit - millis()) > 0:
        sleep(delta / 1000)


def show(displays, decisions, info, on_close):
    def badge(c, n):
        return (
            f"{d.run.SKU}   ·   {c}",
            f"이 카트 · 배송 포함 {n:,}원 · 열 때 다시 확인",
        )

    arms = {k: {"candidate": v, "status": "ready"} for k, v in decisions.items()}
    calibrate = d.run.calibrate

    def observe(*args):
        on_close()
        return calibrate(*args)

    with (
        patch.object(d.run, "TARGET", guard.PRICE),
        patch.object(d.run, "badge", badge),
        patch.object(d.run, "calibrate", observe),
        patch.object(d, "MODES", MODES),
    ):
        lanes = d.show(displays, arms, "TEA-51×2 + TEA-52×1", info, guard.PRICE, 312700)
    if not any(decisions.values()):
        on_close()
    return lanes


def trial(ask, client, ids, pages, displays, seen, index):
    kind = CASES[index]
    order = MODES[index % 4 :] + MODES[: index % 4]
    before = s.control(ask, client, "create", limit=2, members=s.CATALOG, seconds=30)
    code = before["code"]
    permit = merchant.permit(ask, client, code, kind != "denied")
    start = millis()
    watches = s.watches(ids, start, s.DESC, guard.PRICE)
    lines = s.lines(ids, 51, 52)

    def reference():
        return d.guest(client, seen, lines, watches, before)[1]

    def edit(n):
        return s.control(ask, client, "edit", limit=n, code=code, members=s.CATALOG)

    carts = {}
    origins = {}
    earlier = reference()

    def phase(k, register):
        mode = k.split("_")[0]
        page = pages[1 if mode == "html" else 2]
        owner = b.Grant(
            d.agent.Plan(page, watches, mode == "json", 1), mode, "first", 1
        )
        log = {"start": millis(), "checks": [], "reads": []}

        def fetch(route):
            require(page.path() == route, "Unexpected page")
            data = r.read(client, page)
            log["reads"].append(data)
            return s.raw(data, page)

        def consent(g):
            require(owner == g, "Wrong grant")
            log["checks"].append(millis())
            return True

        def quote(basket, c):
            require(
                not register
                and basket == lines
                and c == code.lower()
                and k not in carts,
                "Unexpected cart",
            )
            box = carts[k] = merchant.Basket(client, owner, lines, after)
            origins[k] = monotonic_ns()
            reply, log["cart"], log["receipt"] = box.initial(seen, ref(index, k))
            return reply

        def run():
            params = {"permitted": consent, "clock": millis, "fetch": fetch}
            with closing(sqlite3.connect(Path(folder) / f"{k}.db")) as db:
                if register:
                    b.enroll(db, owner, **params)
                    return "enrolled", None
                return b.wake(db, owner, read_cart=quote, **params)

        status, candidate = run()
        require(
            status == ("enrolled" if register else "ready"),
            "Missing registration or opportunity",
        )
        log.update(status=status, candidate=candidate, finish=millis())
        if not register:
            prev = client.count, len(log["checks"])
            log["repeat"], item = run()
            require(
                item is None and (client.count, len(log["checks"])) == prev,
                "Repeated opportunity",
            )
        return log

    with TemporaryDirectory() as folder:
        baseline = {k: phase(k, True) for k in order}
        after = edit(0)
        arms = {k: phase(k, False) for k in order}
    restore = edit(2) if kind in ("cut1", "cut2", "expired", "changed") else None
    approved = kind != "withdrawn"
    event = millis()
    actual = reference()
    if kind in ("cut1", "cut2", "expired"):
        cutoff = max(v["receipt"]["until"] for v in arms.values() if v["receipt"])
        if kind == "expired":
            wait(cutoff)
    additions = (
        {k: carts[k].check(add=True) for k in order} if kind == "changed" else {}
    )

    def observe():
        return {k: carts[k].check() for k in order} if approved else {}

    pre = observe()
    offers = {}
    for k in order:
        log = arms[k]
        now = millis()
        elapsed = (monotonic_ns() - origins[k]) // 1000000
        same = k not in additions
        if ref(index, k):
            q = log["cart"]
            decision = guard.decide(
                log["receipt"],
                request=ref(index, k),
                candidate=log["candidate"],
                cap=guard.PRICE,
                start=q["start"],
                finish=q["finish"],
                now=now,
                elapsed=elapsed,
                permitted=approved,
                unchanged=same,
            )
        else:
            decision = (
                "withdrawn"
                if not approved
                else "recheck"
                if not same
                else "expired"
                if now + 600 > after["end"] * 1000
                else "show"
            )
        offers[k] = log["candidate"] if decision == "show" else None
        log.update(
            decision=decision, now=now, elapsed=elapsed, approved=approved, same=same
        )

    post = {}

    def on_close():
        nonlocal closed, post
        require(closed is None, "Duplicated observation")
        closed = millis()
        post = observe()

    closed = None
    lanes = show(displays, offers, after, on_close)
    later = {}
    if kind in ("cut1", "cut2"):
        wait(cutoff)
        later = observe()
        for log in later.values():
            log["return"] = guard.reopen(
                permitted=approved,
                same_cart=True,
                amount=log["result"]["totals"][-1],
                cap=guard.PRICE,
            )
    revoke = merchant.permit(ask, client, code, False)
    drop = s.control(ask, client, "drop")
    print(
        kind,
        {
            k: (
                arms[k]["decision"],
                pre[k]["result"]["totals"][-1] if pre else None,
                lanes[k]["ms"],
            )
            for k in order
        },
        flush=True,
    )
    return {
        "kind": kind,
        "before": before,
        "permit": permit,
        "start": start,
        "earlier": earlier,
        "baseline": baseline,
        "after": after,
        "arms": arms,
        "restore": restore,
        "event": event,
        "actual": actual,
        "additions": additions,
        "pre": pre,
        "lanes": lanes,
        "closed": closed,
        "post": post,
        "later": later,
        "revoke": revoke,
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
            trial(ask, client, ids, pages, displays, seen, i) for i in range(len(CASES))
        ]
        require(hashes == sources(), "Source drift")
        return {
            "writer": "pledge",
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
