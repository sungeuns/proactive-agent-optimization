"""A blank opt-in agent receives its first public offer and independent archive."""

import hashlib
import json
import os
import socket
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_daybook_agent as agent
from tools import offerwatch_renew_reprice as link
from tools.offerwatch_renew_reprice_duration import duration

from . import catch_renew_daybook_cases as plan
from . import catch_renew_reprice_live as store
from .catch_renew_floor_live import HERE, lab, nd, runtime, shop, wire
from .catch_renew_reprice_live import (
    MS,
    NS,
    ZONE,
    need,
    observation,
    sleep_until,
    stamp,
)

APP = Path("/lab/cart.pyz")


def price(quote):
    return quote[2]["bill"]["total"]


def register(i, home, sku):
    private = home / str(i)
    private.mkdir(mode=0o700)
    db = private / "watch.db"
    sale = private / "seller"
    for path in (sale, private / agent.FILE):
        link.update(path, agent.PENDING)
    config = (agent.a.WATCH + f"\nDemo,{sku},63122,100000,5000\n").encode()
    start = NS()
    agent.enroll(db, config, consent=True, include=True)
    return db, sale, start


def run(ctx, desk, pool, sku, mode, number, rep, panels):
    def change(add, extra):
        return ctx[0](
            "shelf", op="rp_edit", sku=sku, area=ZONE, add=add, notify=ZONE, extra=extra
        )

    now = observation(ctx, sku)
    need(price(now) == 100000)
    with ExitStack() as stack:
        home = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        paths = list(pool.map(lambda i: register(i, home, sku), range(10)))

        def boot(p):
            db, sale, _ = p
            listener = link.listen(APP, db, sale)
            host = listener.__enter__()
            stack.push(listener)
            need(host.items() == [])
            return host

        people = list(pool.map(boot, paths))
        edit = change(True, 1) if mode == "late" else None
        proof = observation(ctx, sku)
        need(price(proof) == 100000 + int(mode == "late"))
        start = stamp() + 180
        expiry = start + 4000
        inputs = []
        for i in range(10):
            fmt, method = plan.order(i, number, rep)
            table, public, archive = plan.inputs(
                panels, sku, now[1] // MS, expiry, fmt, method
            )
            inputs.append(
                {
                    "screen": i,
                    "format": fmt,
                    "method": method,
                    "enrolled": paths[i][2],
                    "source": [
                        [len(x), hashlib.sha256(x).hexdigest()]
                        for x in (table, public, archive)
                    ],
                    "files": (public, archive),
                    "issued": None,
                    "cart": None,
                    "again": None,
                    "claim": None,
                    "final": None,
                    "timeout": None,
                    "revoked": None,
                }
            )

        def handle(r):
            i = r["screen"]
            db, sale, _ = paths[i]
            host = people[i]
            public, archive = r.pop("files")
            r["start"] = NS()
            link.update(sale, public)
            if archive != agent.PENDING:
                link.update(db.parent / agent.FILE, archive)
            r["published"] = NS()
            r["woke"] = host.wake(max(0, (start + 2550 - stamp()) / 1000))
            r["at"] = NS()
            checks = host.items()
            r["items"] = checks
            if not r["woke"] or not checks or stamp() >= start + 2550:
                return
            (item,) = checks
            need(item == {"sku": sku, "revision": 9, "total": 100000, "until": expiry})
            if mode == "withdraw":
                r["revoked"] = agent.revoke(db)
            r["cart"] = observation(ctx, sku)
            bill = r["cart"][2]["bill"]
            r["again"] = host.items()
            evidence = (
                agent.a.CART
                + f"\nDemo,{sku},63122,9,{r['cart'][1] // MS},{bill['total']},1\n"
            ).encode()
            r["claim"] = agent.resolve(db, sale, evidence)
            r["final"] = host.items()
            if r["claim"] != {"status": "claimed", "items": checks}:
                return
            need(
                bill["status"] == 201
                and bill["total"] == 100000
                and r["again"] == checks
                and not r["final"]
            )
            at = NS()
            if at // MS < start + 2550:
                ms = duration(expiry, at // MS)
                need(ms)
                r["timeout"] = ms
                hint = desk[i].send(sku, ms)
                r["issued"] = [at, NS(), hint]

        need(stamp() < start and all(d.state() == "blank" for d in desk))
        sleep_until(start * MS)
        work = [pool.submit(handle, r) for r in inputs]
        frames = []
        for j in range(166):
            sleep_until((start + j * 25) * MS)
            frames.append([[NS(), screen.state()] for screen in desk])
        for x in work:
            x.result()
        need(all(d.state() == "blank" for d in desk))
        reset = change(False, 1) if edit else None
        print(
            mode,
            "requests",
            sum(bool(r["issued"]) for r in inputs),
            flush=True,
            file=sys.stderr,
        )
        return {
            "scene": mode,
            "sku": sku,
            "start": start,
            "now": now,
            "edit": edit,
            "proof": proof,
            "reset": reset,
            "lanes": inputs,
            "frames": frames,
        }


def request(ctx, sku):
    trace = []
    t = NS()
    before = store.lab.clock()
    status, doc = store.lab.request(
        ctx[2],
        ctx[3],
        {"X-OW-View": "daily"},
        trace,
        0,
        "lab-quote",
        {"sku": sku, "zone": ZONE},
    )
    ns = store.lab.clock() - before
    need(
        status == 200
        and doc["shop"] == "Demo"
        and len(doc["rows"]) == (12 if sku == "*" else 1)
    )
    return {"start": t, "end": NS(), "doc": doc, "ns": ns, "trace": trace}


def panels_for(ctx, rep):
    panels = []
    for j in range(8):
        updated = ctx[0]("shelf", op="book_set", prices=plan.prices(j), history=j < 7)
        block = {"update": updated}
        for method in ("one", "all") if (j + int(rep)) % 2 else ("all", "one"):
            block[method] = (
                request(ctx, "*")
                if method == "all"
                else [request(ctx, k) for k in plan.SKUS]
            )
        need(block["all"]["doc"]["rows"] == [x["doc"]["rows"][0] for x in block["one"]])
        block["carts"] = [observation(ctx, k) for k in plan.SKUS]
        for k, cart in zip(plan.SKUS, block["carts"], strict=True):
            need(
                price(cart)
                == plan.prices(j)[k] + 4000 + 6000 * (j < 7 and k == "RP-12")
            )
        panels.append(block)
        print("panel", j, flush=True, file=sys.stderr)
    return panels


def study(root, mode):
    rep = mode == "repeat"
    with ExitStack() as stack:
        ctx = stack.enter_context(lab.service(root))
        ask, meta, _, _, log = ctx
        ids = ask("shelf", op="rp_create")
        meta["catalog"] = ids
        ctx = (ask, meta | {"ids": ids}, *ctx[2:])
        meta["panels"] = panels_for(ctx, rep)
        screens = [stack.enter_context(nd.desktop()) for _ in plan.LANES]
        meta.update(store.capture(screens))
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=len(plan.LANES)))
        cases = plan.CASES[::-1] if rep else plan.CASES
        meta["runs"] = [
            run(ctx, screens, pool, k, s, i, rep, meta["panels"])
            for i, (s, k) in enumerate(cases)
        ]
        meta["metrics"] = [json.loads(x) for x in log.read_text().splitlines()]
    return meta


def main(mode):
    need(
        socket.if_nameindex() == [(1, "lo")]
        and not Path("/home").exists()
        and HERE == Path("/lab/optional")
    )
    need(mode in ("first", "repeat"))
    os.umask(0o077)
    root = runtime.HERE
    src = (root / "bootstrap.php").read_text()
    tag = "if ($role==='store_return')"
    shelf = lab.SHELF.read_text()
    anchor = "if ($input['op']==='close')"

    def fragment(name):
        return "\n".join(
            (HERE / ("catch_renew_" + k + name + ".php"))
            .read_text()
            .removeprefix("<?php")
            for k in ("reprice", "daybook")
        )

    edge = lab.EDGE.read_text()
    guard = "/^OW-[A-H]$/D"
    pos = "if ($path!=='lab-quote')"
    need(
        src.count(tag)
        == shelf.count(anchor)
        == edge.count(guard)
        == edge.count(pos)
        == 1
    )
    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.object(runtime, "HERE", Path(tmp)),
        patch.object(lab, "EDGE", Path(tmp) / "edge.php"),
    ):
        lab.EDGE.write_text(
            edge.replace(guard, "/^RP-(0[1-9]|1[0-2])$/D").replace(
                pos, fragment("_rate") + pos
            )
        )
        for source, dest in [
            ("reprice_events", "events"),
            ("rateshift_hooks", "previous"),
        ]:
            (runtime.HERE / (dest + ".php")).write_bytes(
                (
                    Path("/lab/tools") / ("offerwatch_renew_" + source + ".php")
                ).read_bytes()
            )
        (runtime.HERE / "bootstrap.php").write_text(src.replace(tag, shop.HOOK + tag))
        (runtime.HERE / "shelf.php").write_text(
            shelf.replace(anchor, fragment("") + anchor)
        )
        (runtime.HERE / "patch.php").write_bytes((root / "patch.php").read_bytes())
        meta = study(root, mode)
    print(wire(meta).decode())


if __name__ == "__main__":
    main(sys.argv[1])
