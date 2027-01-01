"""Compare eligible lists and public minimums on one host. No real users or orders."""

import shutil
import sqlite3
from contextlib import closing
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import lantern_flock_price as floor
from tools.lantern_cart import delivered

from . import lantern_flock_choice_run as choice
from .lantern_flock_choice_run import agent, e, f, millis, r, require, run, shop, x
from .lantern_flock_run import lab

PLAN = "research/lantern-flock-price-plan.ko.md"
PHP = "optional/lantern_flock_prices.php"
POSITIONS = (10, 1, 100, 2, 50, 3, 20, 5)
MODES = ("list", "plain", "marked")


def sources():
    return choice.sources() | {
        k: e.sha(k)
        for k in (
            PHP,
            PLAN,
            "optional/lantern_flock_price_run.py",
            "tools/lantern_flock_price.py",
        )
    }


def router(dest, source):
    route = x.router(dest, source)
    shutil.copyfile(
        lab.ROOT / PHP,
        dest / "wordpress/wp-content/mu-plugins/lantern_flock_prices.php",
    )
    return route


def price(ask, client, code=None):
    request = {"op": "audit", "code": code} if code else {"op": "vary"}
    ask("versions", flock_prices=request)
    return shop.store.read(client.metrics.with_name("flock-prices.json"))


def guest(client, watch, code, end, seen):
    """A fresh anonymous GET and one scoped Store API batch. Never log tokens."""
    prefix = lab.h.lab.PREFIX
    send = client.send
    fresh = []

    def call(verb, path, headers, body=None):
        if verb == "GET":
            require(
                path == prefix + "cart" and not headers and body is None and not fresh,
                "Expected one guest",
            )
            data, tokens, cost = send(verb, path, headers)
            key = tokens["Cart-Token"]
            require(key and key not in seen, "Reused guest")
            seen.add(key)
            fresh.append(tokens.copy())
            return data, tokens, cost
        require(
            verb == "POST" and path == prefix + "batch" and fresh == [headers],
            "Unbound guest",
        )
        change, item, ticket = body["requests"]
        require(
            change["path"] == prefix + "cart/update-customer"
            and item["path"] == prefix + "cart/add-item"
            and item["body"] == {"id": watch.item, "quantity": 1}
            and ticket["path"] == prefix + "cart/apply-coupon"
            and ticket["body"] == {"code": "save10"}
            and all(
                b["headers"] == {"Nonce": headers["Nonce"]}
                for b in (change, item, ticket)
            ),
            "Wrong guest sequence",
        )
        ticket["body"] = {"code": code}
        return send(verb, path, headers, body)

    begin = millis()
    with patch.object(client, "pid", watch.item), patch.object(client, "send", call):
        cart, status, bills = client.fresh(watch.country)
    total = delivered(watch.watch(code, end), cart) if cart else None
    amounts = None
    if cart:
        amounts = [
            int(cart["totals"][k])
            for k in ("total_items", "total_discount", "total_shipping", "total_price")
        ]
        delta = int(watch.sku.split("-")[1]) - 51
        require(
            amounts == [104200 + delta, 10000, 0, 94200 + delta]
            and total == 94200 + delta,
            "Unexpected price",
        )
    require(
        status == [200, 201, 200 if cart else 400]
        and len(bills) == 2
        and len(fresh) == 1,
        "Unknown guest result",
    )
    log = {
        "start": begin,
        "finish": millis(),
        "item": watch.item,
        "sku": watch.sku,
        "code": code.upper(),
        "http": status,
        "amounts": amounts,
        "wire": sum(b["wire"] for b in bills),
    }
    return (watch.merchant, True, cart), log


def form(ids, issue, audit, mode):
    marked = mode == "marked"
    body = e.base.forms(e.body(ids, issue, None, 1))[marked]
    if mode == "list":
        return body
    rows = tuple(
        (pid, sku, price - audit["discount"]) for pid, sku, price in audit["items"]
    )
    return body + "\n" + floor.appendix(rows, marked=marked)


def order_for(slot):
    idx = POSITIONS.index(slot)
    return (
        MODES[idx % 3 :] + MODES[: idx % 3]
        if idx % 2 == 0
        else (MODES[idx % 3 :] + MODES[: idx % 3])[::-1]
    )


def ranking(pairs, start, slot):
    options = list(f.subjects(pairs, start, start + 60000))
    options.insert(slot - 1, options.pop(0))
    return tuple(options)


def trial(ask, client, ids, pairs, page, displays, seen, slot):
    initial = e.post(ask, client, lists=[[ids[0]]], denied=False)
    offer = initial["rows"][0]
    before = price(ask, client, offer["code"])
    baseline = {}
    arms = {}
    start = millis()
    options = ranking(pairs, start, slot)
    order = order_for(slot)

    def phase(log, k, issued, audited):
        log["save"] = x.command(
            ask, client, "static", html=form(ids, issued, audited, k)
        )
        log["reads"] = []

        def fetch(path):
            require(not log["reads"] and path == page.path(), "Page drift")
            entry = r.read(client, page)
            log["reads"].append(entry)
            data = deepcopy(entry["data"])
            html = data["content"]["rendered"]
            require(html.endswith("\n"), "WordPress newline")
            data["content"]["rendered"] = html[:-1]
            return page.merchant, path, True, data

        return fetch

    def quote(w, code):
        require(code == offer["code"].lower(), "Wrong coupon")
        return guest(client, w, code, offer["end"], seen)

    with TemporaryDirectory() as folder:

        def invoke(k, current=None, after=None):
            registered = current is not None
            plan = agent.Plan(page, options, k == "marked", 1)
            engine = agent if k == "list" else floor

            def permitted(value, *, guaranteed=False):
                return plan == value and guaranteed is (k != "list")

            log = {}
            fetch = phase(log, k, current or initial, after or before)
            path = Path(folder) / (k + ".sqlite")
            cfg = {"clock": millis, "permitted": permitted, "fetch": fetch}
            if registered:
                log["carts"] = []

                def cart(w, code):
                    require(not log["carts"], "Over budget")
                    result, cost = quote(w, code)
                    log["carts"].append(cost)
                    return result

                cfg["read_cart"] = cart
            log["start"] = millis()
            with closing(sqlite3.connect(path)) as db:
                if registered:
                    log["status"], log["candidate"] = engine.wake(db, plan, **cfg)
                else:
                    engine.enroll(db, plan, **cfg)
            log["finish"] = millis()
            if registered:
                prev = client.count
                with closing(sqlite3.connect(path)) as db:
                    log["repeat"] = list(engine.wake(db, plan, **cfg))
                require(
                    prev == client.count
                    and log["repeat"]
                    == ["spent" if log["candidate"] else "exhausted", None],
                    "Repeated guest",
                )
            log["closed"] = millis()
            return log

        for k in order:
            baseline[k] = invoke(k)
        target = options[slot - 1]
        ref = quote(target, offer["code"].lower())[1]
        require(not ref["amounts"], "Existing offer")
        current = e.post(
            ask,
            client,
            lists=[[ids[0], *ids[50:150]]],
            prior=offer["code"],
            denied=False,
        )
        after = price(ask, client, offer["code"])
        truth = quote(target, offer["code"].lower())[1]
        require(truth["amounts"][-1] == 94200, "Lost reference")
        for k in order:
            arms[k] = invoke(k, current, after)
        lanes = choice.show(displays, arms, target.sku, offer)
    print(
        slot,
        [(k, arms[k]["status"], lanes[k]["ms"], lanes[k]["different"]) for k in order],
        flush=True,
    )
    return {
        "slot": slot,
        "order": list(order),
        "initial": initial,
        "before": before,
        "start": start,
        "baseline": baseline,
        "reference": ref,
        "current": current,
        "after": after,
        "truth": truth,
        "arms": arms,
        "lanes": lanes,
        "closed": millis(),
    }


def measure():
    hashes = sources()
    with (
        patch.object(shop, "router", router),
        shop.shop() as (ask, versions, client, setup),
        patch.object(run, "MODES", MODES),
        patch.object(choice, "MODES", MODES),
        run.desktops() as displays,
    ):
        ids = setup["ids"]
        page = x.pages(ask, client)[0]
        changed = price(ask, client)
        items = f.catalog(client, ids)
        background = e.post(
            ask,
            client,
            lists=[[ids[0], *ids[50:150]]] + [[i] for i in ids[250:399]],
            denied=False,
        )
        offer = background["rows"][0]
        audit = price(ask, client, offer["code"])
        seen = set()
        users = ranking(items["pairs"], millis(), 1)
        truth = [
            guest(client, w, offer["code"].lower(), offer["end"], seen)[1]
            for w in users
        ]
        require(
            [row["amounts"][-1] for row in truth] == list(range(94200, 94300)),
            "Reference cart drift",
        )
        print("confirmed", len(truth), flush=True)
        rows = [
            trial(ask, client, ids, items["pairs"], page, displays, seen, slot)
            for slot in POSITIONS
        ]
        require(hashes == sources(), "Source drift")
        return {
            "writer": "flock-price",
            "versions": versions,
            "setup": setup,
            "page": asdict(page),
            "catalog": items,
            "sources": hashes,
            "prices": changed,
            "background": background,
            "audit": audit,
            "truth": truth,
            "requests": client.count,
            "guests": len(seen),
            "orders": ask("orders")["count"],
            "rows": rows,
        }


if __name__ == "__main__":
    e.prior.res.exp.clock.keep(measure())
