"""One cart and a fresh comparison before and after the shipping threshold. No real users or orders."""

import shutil
import sqlite3
import time
from contextlib import closing
from copy import deepcopy
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import lantern_tide as t
from tools.lantern_tide_pair import amounts, pair

from . import lantern_flock_choice_run as choice
from .lantern_flock_choice_run import agent, e, millis, r, require, run, shop, x
from .lantern_flock_run import lab

PLAN = "research/lantern-tide-plan.ko.md"
PHP = "optional/lantern_tide.php"

MODES = t.MODES
GROUPS = (
    ("limit", "KR", (51, 52), 105000, "save"),
    ("net", "JP", (51, 52), 120000, "save"),
    ("edge", "KR", (53, 54, 51), 105000, "coupon"),
    ("two", "JP", (51, 53, 54), 120000, "save"),
    ("prior", "KR", (53, 51, 52, 54), 120000, "save"),
    ("rise", "JP", (51, 53, 52, 54), 100000, "save"),
    ("intent", "KR", (51, 52, 53, 54), 120000, "coupon"),
    ("flat", "JP", (54, 53, 52), 105000, "save"),
)
NEG = ("none", "same", "cap", "withdraw", "during", "race")
CASES = tuple(
    (*g, flag) for j, g in enumerate(GROUPS) for flag in (j % 2 == 0, j % 2 != 0)
) + tuple(
    (kind, "KR", (51, 52), 90000 if kind == "cap" else 105000, "save", True)
    for kind in NEG
)


def sources():
    return choice.sources() | {
        k: e.sha(k)
        for k in (
            PHP,
            PLAN,
            "optional/lantern_tide_run.py",
            "tools/lantern_tide.py",
            "tools/lantern_tide_pair.py",
            "tools/lantern_cart.py",
        )
    }


def router(dest, source):
    route = x.router(dest, source)
    shutil.copyfile(
        lab.ROOT / PHP,
        dest / "wordpress/wp-content/mu-plugins/lantern_tide.php",
    )
    return route


def audit(ask, client, op, code=None):
    ask("versions", tide={"op": op, **({"code": code} if code else {})})
    return shop.store.read(client.metrics.with_name("tide.json"))


def guest(client, watch, code, end, seen):
    """A fresh anonymous GET and one scoped Store API batch. Never log tokens."""
    prefix = lab.h.lab.PREFIX
    send = client.send
    fresh = []
    added = []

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
        data, tokens, cost = send(verb, path, headers, body)
        added.append(data["responses"][1]["body"])
        return data, tokens, cost

    begin = millis()
    with patch.object(client, "pid", watch.item), patch.object(client, "send", call):
        cart, status, bills = client.fresh(watch.country)

    w = watch.watch(code, end)
    (item,) = added
    before, after = pair(w, item, cart) if cart else (amounts(w, item), None)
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
        "amounts": after,
        "before": before,
        "wire": sum(b["wire"] for b in bills),
    }
    return (watch.merchant, True, item, cart), log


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
        # Product text must be distinguishable, in addition to code and amount.
        with (
            patch.object(run, "SKU", "TEA-151"),
            patch.dict(run.native.PANEL, {"foil": run.badge(code, total)}),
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


def trial(ask, client, ids, page, displays, seen, pos):
    kind, country, prefs, limit, intent, basis = CASES[pos]
    watched = sorted(ids[i - 1] for i in prefs)
    old = watched if kind == "same" else [ids[52]] if kind == "prior" else []
    new = [] if kind == "none" else watched

    def shipping(flag):
        ask("zones", op="set", country=country, before_coupon=flag)

    audit(ask, client, "reset")
    shipping(not basis)
    initial = e.post(ask, client, lists=[[ids[0], *old]], denied=False)
    offer = initial["rows"][0]
    code = offer["code"]

    def check(flag):
        z = audit(ask, client, "audit", code)
        require(
            z["zones"][country]["before_coupon"] is flag and z["end"] == offer["end"],
            "Condition drift",
        )
        return z

    before = check(not basis)
    start = millis()
    options = tuple(
        replace(
            e.base.watch_for(
                {"id": ids[i - 1], "sku": f"TEA-{i}"},
                start,
                {"kind": "shipping" if country == "JP" else "add"},
            ),
            ceiling=limit,
        )
        for i in prefs
    )
    order = MODES[pos % 3 :] + MODES[: pos % 3]
    if pos % 2:
        order = order[::-1]

    def quote(w):
        return guest(client, w, code.lower(), offer["end"], seen)

    def phase(k, a, returning):
        request = t.Request(agent.Plan(page, options, k == "json", 1), k, intent)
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
                shipping(False)
                log["change"] = check(False)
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
        ref = quote(options[0])[1]
        if kind == "rise":
            audit(ask, client, "rise")
        shipping(basis)
        current = e.post(ask, client, lists=[[ids[0], *new]], denied=False, prior=code)
        after = check(basis)
        truth = [quote(w)[1] for w in options]
        arms = {}
        for k in order:
            if kind == "race":
                shipping(basis)
                arms[k] = phase(k, check(basis), True)
            else:
                arms[k] = phase(k, after, True)
        final = [quote(w)[1] for w in options] if kind == "race" else []
        # The changed-rule control can render a stale answer. Calibrate it
        # against the original quote and score correctness separately.
        winner = next(
            (
                row
                for row in truth
                if row["item"] not in old
                and row["amounts"]
                and row["amounts"][3] <= limit
                and (intent == "coupon" or row["amounts"][3] < row["before"][3])
            ),
            None,
        )
        sku, total, without = (
            (winner["sku"], winner["amounts"][3], winner["before"][3])
            if winner
            else (None, None, None)
        )

        def badge(c, n):
            return (
                f"OfferWatch   /   {run.SKU}   ·   {c}",
                f"배송 포함  쿠폰 없이 {without:,}원  ·  적용 {n:,}원",
            )

        with patch.object(run, "TARGET", total), patch.object(run, "badge", badge):
            lanes = show(displays, arms, sku, offer, total, without)
    print(
        pos + 1,
        kind,
        basis,
        [(k, arms[k]["status"], lanes[k]["ms"], lanes[k]["different"]) for k in order],
        flush=True,
    )
    return {
        "kind": kind,
        "country": country,
        "prefs": list(prefs),
        "limit": limit,
        "intent": intent,
        "basis": basis,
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
        prices = audit(ask, client, "base")
        data, log = shop.s.fetch(client, shop.s.path(ids[50:54]))
        pairs = [[w["id"], w["sku"]] for w in data]
        require(
            pairs == [[ids[j], f"TEA-{j + 1}"] for j in range(50, 54)],
            "Wrong public products",
        )
        seen = set()
        rows = [
            trial(ask, client, ids, page, displays, seen, i) for i in range(len(CASES))
        ]
        require(hashes == sources(), "Changed sources")
        return {
            "writer": "tide",
            "versions": versions,
            "setup": setup,
            "sources": hashes,
            "page": asdict(page),
            "prices": prices,
            "catalog": {**log, "pairs": pairs},
            "requests": client.count,
            "guests": len(seen),
            "orders": ask("orders")["count"],
            "rows": rows,
        }


if __name__ == "__main__":
    e.prior.res.exp.clock.keep(measure())
