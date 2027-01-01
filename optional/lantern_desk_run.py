"""Matched checkout GETs after reopening the same guest session. Offline lab only."""

import sqlite3
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import lantern_desk as desk

from . import lantern_desk_shop as t
from . import lantern_pledge_run as previous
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

MODES = ("only", "pair", "fresh")
CASES = (
    "stable",
    "cap",
    "rise",
    "fall",
    "one",
    "none",
    "race",
    "expired",
    "protected",
    "withdrawn",
)
PLAN = "research/lantern-desk-plan.ko.md"


def sources():
    return previous.sources() | {
        name: e.sha(name)
        for name in (
            PLAN,
            t.PHP,
            "tools/lantern_desk.py",
            "optional/lantern_desk_shop.py",
            "optional/lantern_desk_run.py",
        )
    }


def read(box, records, route="checkout", request=None):
    cart, log = t.read(box, route, request)
    try:
        checked = desk._snapshot(box.policy, box.lines, cart)["totals"][-1]
    except desk.INVALID:
        checked = None
    log.update(
        checked=checked,
        shipping=[
            cart["has_calculated_shipping"],
            len(cart["shipping_rates"]),
            cart["totals"]["total_shipping_tax"],
        ],
        totals=[
            None if cart["totals"][k] is None else int(cart["totals"][k])
            for k in ("total_items", "total_discount", "total_shipping", "total_price")
        ],
        lines=sorted(
            [
                [
                    v["id"],
                    v["sku"],
                    v["quantity"],
                    v["quantity_limits"]["maximum"],
                    int(v["prices"]["price"]),
                    int(v["totals"]["line_subtotal"]),
                    int(v["totals"]["line_total"]),
                ]
                for v in cart["items"]
            ]
        ),
        codes=[c["code"] for c in cart["coupons"]],
        errors=[x["code"] for x in cart["errors"]],
    )
    records.append(log)
    return cart


def trial(ask, client, ids, pages, displays, seen, index):
    kind = CASES[index]
    shift = index % len(MODES)
    order = MODES[shift:] + MODES[:shift]
    stock = t.control(ask, client, "base")
    before = s.control(ask, client, "create", limit=2, members=s.CATALOG, seconds=30)
    code = before["code"]
    permit = merchant.permit(ask, client, code, True)
    start = millis()
    watches = s.watches(ids, start, s.DESC, guard.PRICE)
    lines = s.lines(ids, 51, 52)

    def reference():
        return d.guest(client, seen, lines, watches, before)[1]

    def edit(n):
        return s.control(ask, client, "edit", limit=n, code=code, members=s.CATALOG)

    carts = {}

    earlier = reference()

    def phase(k, register):
        mode = "json"
        page = pages[2]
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

            reply, log["cart"], log["receipt"] = box.initial(
                seen,
                previous.ref(MODES.index(k), "json_hold")
                if kind in ("expired", "protected")
                else None,
            )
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

    closed = None

    def on_close():
        nonlocal closed
        require(closed is None, "Repeated panel")
        closed = millis()

    with patch.object(previous, "MODES", MODES):
        lanes = previous.show(
            displays, {k: arms[k]["candidate"] for k in MODES}, after, on_close
        )

    opened = {k: {"records": []} for k in order}
    race = (
        read(carts["pair"], opened["pair"]["records"], "cart")
        if kind == "race"
        else None
    )
    restore = edit(2) if kind in ("cap", "race", "expired", "protected") else None
    if kind == "expired":
        wait(max(log["receipt"]["until"] for log in arms.values()))
    change = kind if kind in ("rise", "fall", "one", "none") else "read"
    changed = t.control(ask, client, change)
    allowed = kind != "withdrawn"
    for k in order:
        records = opened[k]["records"]
        box = carts[k]
        req = f"R{index + 1:05}" if k == "fresh" and allowed else None
        prior = None
        if allowed:
            if k == "pair":
                prior = race if race is not None else read(box, records, "cart")
            for _ in range(10 if kind == "cap" and k == "only" else 1):
                body = read(box, records, request=req)
            last = records[-1]
        now = millis()
        result = desk.decide(
            box.policy,
            lines,
            body if allowed else None,
            preview=last["preview"] if allowed else None,
            proof=last["proof"] if allowed else None,
            request=req,
            earlier=prior,
            start=records[0]["start"] if prior else last["start"] if allowed else now,
            finish=last["finish"] if allowed else now,
            now=now,
            permitted=allowed,
            same_guest=True,
        )
        opened[k].update(now=now, result=list(result))
    control = []
    if allowed:
        for k in order:
            read(carts[k], control, "cart")
    check = t.control(ask, client, "read")
    reset = t.control(ask, client, "base")
    revoke = merchant.permit(ask, client, code, False)
    drop = s.control(ask, client, "drop")
    print(kind, [(k, opened[k]["result"], lanes[k]["ms"]) for k in order], flush=True)
    return {
        "kind": kind,
        "stock": stock,
        "before": before,
        "permit": permit,
        "start": start,
        "earlier": earlier,
        "baseline": baseline,
        "after": after,
        "arms": arms,
        "lanes": lanes,
        "closed": closed,
        "restore": restore,
        "changed": changed,
        "opened": opened,
        "control": control,
        "check": check,
        "reset": reset,
        "revoke": revoke,
        "drop": drop,
    }


def measure():
    hashes = sources()
    with (
        patch.object(shop, "router", t.router),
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
            "writer": "desk",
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
