"""Opposing a new observation with reuse across a registration, return or quote."""

import sqlite3
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import lantern_wave_run as regular
from .lantern_wave_run import b, d, e, millis, public, require, s, scale, shop, wave, x

CASES = ("prior", "miss", "undo")


def sources():
    return regular.sources() | {
        "optional/lantern_wave_race_run.py": e.sha("optional/lantern_wave_race_run.py")
    }


def trial(ask, client, ids, pages, displays, seen, kind):
    page = pages[2]
    before = s.control(ask, client, "create", limit=2, members=s.CATALOG, seconds=30)
    code = before["code"]
    publish = public.permit(ask, client, code, True)
    start = millis()
    owner = regular.buyer(ids, page, start, 0, 100)

    def change(cap):
        return s.control(ask, client, "edit", code=code, members=s.CATALOG, limit=cap)

    def read():
        return public.read(client, page)

    def phase(k, registering, stored):
        log = {"reads": [], "cart": None, "uses": [], "start": millis(), "checks": []}
        stamp = None

        def load(path):
            nonlocal stamp
            require(path == page.path(), "Wrong source")
            stamp = read()
            log["reads"].append(stamp)
            return regular.reply(page, stamp)

        config = {"clock": millis, "load": load, "permitted": lambda pg: pg == page}

        def observe(path):
            # Reuse exactly one observation per trial, isolating the targeted step.
            past = stored if stamp is None else (stamp if kind == "undo" else None)
            if k == "reuse" and past is not None:
                now = millis()
                require(
                    path == page.path()
                    and past["finish"] <= now < past["start"] + 1000,
                    "Not within one second",
                )
                response = regular.reply(page, past)
                _, expiry = wave._validate(
                    page, response, past["start"], past["finish"]
                )
                require(now < expiry, "Outside freshness lifetime")
                log["uses"].append(now)
                return s.raw(past, page)
            return wave.fresh(page, **config)

        def consent(g):
            require(g == owner, "Bad grant")
            log["checks"].append(millis())
            return True

        def quote(lines, c):
            require(
                log["cart"] is None
                and c == code.lower()
                and lines == s.lines(ids, 51, 52),
                "Unexpected cart",
            )
            outcome, log["cart"] = d.guest(
                client, seen, lines, owner.plan.watches, before
            )
            if kind == "undo":
                log["restore"] = change(2)
            return outcome

        def run(fetch):
            file = Path(folder) / f"{k}.db"
            params = {"permitted": consent, "clock": millis, "fetch": fetch}
            with closing(sqlite3.connect(file)) as db:
                if registering:
                    b.enroll(db, owner, **params)
                    return "enrolled", None
                return b.wake(db, owner, read_cart=quote, **params)

        if k == "reuse":
            status, candidate = run(observe)
        else:
            [(status, candidate)] = wave.collect(page, (run,), **config)
        log.update(status=status, candidate=candidate, finish=millis())
        if not registering:
            mark = client.count, len(log["checks"])
            again, item = run(observe)
            require(
                (client.count, len(log["checks"])) == mark and item is None, "Duplicate"
            )
            log["repeat"] = again
        return log

    with TemporaryDirectory() as folder:
        grant = {}
        cases = {}
        earlier = regular.reference(client, seen, ids, start, before)
        if kind == "prior":
            prime = read()
            after = change(0)
        else:
            prime = None
        for k in ("reuse", "group"):
            grant[k] = phase(k, True, prime)
        if kind != "prior":
            if kind == "miss":
                prime = read()
            after = change(0)
        for k in ("reuse", "group"):
            result = phase(k, False, prime if kind == "miss" else None)
            expected = after if kind != "undo" else result["restore"]
            result["actual"] = regular.reference(client, seen, ids, start, expected)
            value = result["candidate"]
            result["lane"] = regular.show(displays, [value] if value else [], after)[
                "0"
            ]
            result["closed"] = millis()
            if kind == "undo" and k == "reuse":
                result["reset"] = change(0)
            cases[k] = result
    revoke = public.permit(ask, client, code, False)
    drop = s.control(ask, client, "drop")
    print(
        kind,
        [(c["status"], c["lane"]["ms"], c["uses"]) for c in cases.values()],
        flush=True,
    )
    return {
        "kind": kind,
        "before": before,
        "publish": publish,
        "start": start,
        "earlier": earlier,
        "prime": prime,
        "baseline": grant,
        "after": after,
        "cases": cases,
        "revoke": revoke,
        "drop": drop,
    }


def measure():
    hashes = sources()
    with (
        patch.object(shop, "router", public.router),
        shop.shop() as (ask, versions, client, setup),
        patch.object(d.run, "MODES", ("0",)),
        d.run.desktops() as displays,
    ):
        ids = setup["ids"]
        pages = x.pages(ask, client)
        vary = s.control(ask, client, "vary")
        catalog = scale.catalog(client, ids)
        seen = set()
        rows = [trial(ask, client, ids, pages, displays, seen, kind) for kind in CASES]
        require(hashes == sources(), "Source drift")
        return {
            "writer": "wave-race",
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
