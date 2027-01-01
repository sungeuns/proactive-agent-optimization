"""Closed WooCommerce guest quote stress test. No network outside the fixture."""

import time
from contextlib import ExitStack, closing
from dataclasses import asdict, replace
from unittest.mock import patch

from tools import lantern_islands_index as index
from tools.lantern_cart import delivered

from . import lantern_islands_many_run as group
from . import lantern_islands_run as x
from .lantern_islands_run import e, lab, millis, r, require, shop

PLAN = "research/lantern-flock-plan.ko.md"
CASES = (
    ("single", 100),
    ("ten", 100),
    ("paced", 100),
    ("paced", 100),
    ("ten", 100),
    ("single", 100),
    ("paced", 10),
)


def sources():
    return group.sources() | {
        k: e.sha(k)
        for k in (
            PLAN,
            "tools/lantern_islands_index.py",
            "optional/lantern_flock_run.py",
        )
    }


def catalog(client, ids):
    data, log = shop.s.fetch(client, shop.s.path(ids[50:150]))
    pairs = [[i["id"], i["sku"]] for i in data]
    require(
        pairs == [[ids[i], f"TEA-{i + 1}"] for i in range(50, 150)], "Wrong catalog"
    )
    return {**log, "pairs": pairs}


def subjects(pairs, start, until):
    return tuple(
        replace(
            e.base.watch_for({"id": pid, "sku": sku}, start, {"kind": "add"}),
            until=until,
        )
        for pid, sku in pairs
    )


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
        require(
            amounts == [104200, 10000, 0, 94200] and total == 94200, "Unexpected price"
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


def trial(ask, client, ids, pairs, page, offer, seen, mode, limit):
    old = e.post(ask, client, lists=[[ids[0]]], prior=offer["code"], denied=False)
    registration = r.read(client, page)
    due = millis() + 1200
    until = due + 12000
    watches = subjects(pairs, registration["start"], until)
    with ExitStack() as stack:
        entries = group.setup_group(stack, watches, page, registration)
        change = e.post(
            ask,
            client,
            lists=[[ids[0], *ids[50:150]]],
            prior=offer["code"],
            denied=False,
        )
        require(millis() < due, "Setup overrun")
        time.sleep(max(0, due - millis()) / 1000)
        start = millis()
        batches = []
        accepted = []
        i = calls = 0
        estimate = 100
        while i < 100 and calls < limit and len(batches) < 10:
            began = millis()
            if began + 600 + (100 + estimate if mode == "paced" else 0) > until:
                break
            stop = min(until - 600, began + 5000)
            batch = entries[i : i + min(10 if mode == "ten" else 100, limit - calls)]
            reads = []
            bills = []
            results = []

            def fetch(path, reads=reads):
                require(path == page.path() and not reads, "Duplicate public request")
                reads.append(r.read(client, page))
                return page.merchant, path, True, reads[-1]["data"]

            def check(w, code, bills=bills, offset=i, current=results):
                nonlocal calls, estimate
                require(
                    w == watches[offset + len(current)]
                    and calls < limit
                    and code == offer["code"].lower(),
                    "Wrong request",
                )
                calls += 1
                result, bill = guest(client, w, code, offer["end"], seen)
                estimate = bill["finish"] - bill["start"]
                bills.append(bill)
                return result

            def allow(w, *, marked, digest, partial, shared):
                return marked and digest and partial and shared and w in watches

            def invoke(items):
                return index.wake_many(
                    items,
                    page,
                    clock=millis,
                    permitted=allow,
                    fetch=fetch,
                    read_cart=check,
                )

            with closing(invoke(batch)) as stream:
                for entry in batch:
                    if mode == "paced" and millis() + estimate > stop:
                        break
                    outcome, payload = next(stream)
                    done = millis()
                    results.append([outcome, payload, done])
                    if outcome == "ready":
                        accepted.append(entry)
                    i += 1
            require(results and len(reads) == 1, "No progress")
            batches.append(
                {
                    "start": began,
                    "read": reads[0],
                    "carts": bills,
                    "results": results,
                    "finish": millis(),
                }
            )
        finish = millis()
        before = client.count
        repeat = list(invoke(tuple(accepted))) if accepted else []
        require(
            repeat == [("spent", None)] * len(accepted) and before == client.count,
            "Double check",
        )
        print(
            mode, limit, len(accepted), calls, len(batches), finish - start, flush=True
        )
        return {
            "mode": mode,
            "limit": limit,
            "previous": old,
            "baseline": registration,
            "change": change,
            "due": due,
            "start": start,
            "finish": finish,
            "batches": batches,
            "repeat": repeat,
            "closed": millis(),
        }


def setup_shop(ask, client, ids):
    pages = x.pages(ask, client)
    items = catalog(client, ids)
    bg = e.post(
        ask,
        client,
        lists=[[ids[i]] for i in (*range(50), *range(150, 250))],
        denied=False,
    )
    offer = bg["rows"][0]
    approved = x.approve(ask, client, {"rows": [offer]})
    build = x.command(ask, client, "build")
    info = {
        "pages": [asdict(p) for p in pages],
        "catalog": items,
        "background": bg,
        "approved": approved,
        "build": build,
    }
    return info, offer, pages[2]


def measure(smoke=False):
    hashes = sources()
    with (
        patch.object(shop, "router", x.router),
        shop.shop() as (ask, versions, client, setup),
    ):
        ids = setup["ids"]
        info, offer, page = setup_shop(ask, client, ids)
        seen = set()
        pairs = info["catalog"]["pairs"]
        at = millis()
        users = subjects(pairs, at, at + 60000)

        def probe(w):
            return guest(client, w, offer["code"].lower(), offer["end"], seen)[1]

        excluded = probe(users[0])
        require(excluded["amounts"] is None, "Already active")
        changed = e.post(
            ask,
            client,
            lists=[[ids[0], *ids[50:150]]],
            prior=offer["code"],
            denied=False,
        )
        truth = [probe(w) for w in (users[:2] if smoke else users)]
        require(all(t["amounts"] for t in truth), "Lost control")
        print("independent", len(truth), flush=True)
        rows = [
            trial(ask, client, ids, pairs, page, offer, seen, *args)
            for args in ((CASES[-1],) if smoke else CASES)
        ]
        require(hashes == sources(), "Source drift")
        return {
            "writer": "flock",
            "versions": versions,
            "setup": setup,
            **info,
            "sources": hashes,
            "requests": client.count,
            "orders": ask("orders")["count"],
            "guests": len(seen),
            "excluded": excluded,
            "change": changed,
            "truth": truth,
            "rows": rows,
        }


if __name__ == "__main__":
    e.prior.res.exp.clock.keep(measure())
