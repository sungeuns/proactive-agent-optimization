"""A blank opt-in agent receives its first public offer and independent archive."""

import hashlib
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_arrival_agent as agent
from tools import offerwatch_renew_reprice as link
from tools import offerwatch_renew_stitch as stitch
from tools.offerwatch_renew_reprice_duration import duration

from . import catch_renew_reprice_live as store
from . import catch_renew_stitch_cases as plan
from .catch_renew_reprice_live import (
    MS,
    NS,
    OTHER,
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


def run(ctx, desk, pool, sku, mode, number, rep):
    def change(add, extra):
        return ctx[0](
            "shelf", op="rp_edit", sku=sku, area=ZONE, add=add, notify=ZONE, extra=extra
        )

    days = []
    for idx, extra in enumerate(plan.FEES[mode]):
        on = change(True, extra)
        quote = observation(ctx, sku)
        check = [observation(ctx, sku) for _ in range(3)]
        need(all(price(quote) == price(q) == 100000 + extra for q in check))
        other = observation(ctx, sku, OTHER) if idx == 6 else None
        off = change(False, extra)
        days.append(
            {"on": on, "quote": quote, "check": check, "other": other, "off": off}
        )
    seller = [price(d["quote"]) for d in days]
    prior = [[price(d["check"][i]) for d in days] for i in range(3)]
    now = observation(ctx, sku)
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
            public, archives = plan.inputs(
                mode, sku, seller, prior, now[1] // MS, expiry, fmt, method
            )
            inputs.append(
                {
                    "screen": i,
                    "format": fmt,
                    "method": method,
                    "enrolled": paths[i][2],
                    "source": [
                        [len(x), hashlib.sha256(x).hexdigest()]
                        for x in (public, *archives)
                    ],
                    "files": (public, archives),
                    "correction": None,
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
            public, archives = r.pop("files")
            r["start"] = NS()
            link.update(sale, public)
            r["offerAt"] = NS()
            sleep_until((start + 250) * MS)
            r["mergeAt"] = NS()
            archive = stitch.combine(public, archives, r["method"])
            r["combined"] = [len(archive), hashlib.sha256(archive).hexdigest()]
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
            if mode == "retract":
                link.update(db.parent / agent.FILE, agent.PENDING)
                r["correction"] = NS()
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
            "days": days,
            "now": now,
            "edit": edit,
            "proof": proof,
            "reset": reset,
            "lanes": inputs,
            "frames": frames,
        }


if __name__ == "__main__":
    with patch.multiple(store, TESTS=plan.CASES, LANES=plan.LANES, run=run):
        store.main(sys.argv[1])
