"""Move the individual check to dispatch time in the isolated merchant lab."""

import sqlite3
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep
from unittest.mock import patch

from . import lantern_wave_run as regular
from .lantern_wave_run import b, d, e, millis, public, require, s, scale, shop, wave, x

CASES = ("stable", "restore", "revoke", "post", "post_revoke")
PLAN = "research/lantern-wave-slot-plan.ko.md"


def sources():
    return regular.sources() | {
        name: e.sha(name) for name in (PLAN, "optional/lantern_wave_slot_run.py")
    }


def wait_until(target):
    while (delay := target - millis()) > 0:
        sleep(delay / 1000)


def trial(ask, client, ids, pages, displays, seen, index):
    kind = CASES[index]
    modes = ("early", "late")[:: -1 if index % 2 else 1]
    page = pages[2]
    before = s.control(ask, client, "create", limit=2, members=s.CATALOG, seconds=30)
    code = before["code"]
    publish = public.permit(ask, client, code, True)
    start = millis()
    owner = regular.buyer(ids, page, start, 0, 100)
    earlier = regular.reference(client, seen, ids, start, before)

    def change(cap):
        return s.control(ask, client, "edit", code=code, members=s.CATALOG, limit=cap)

    def phase(mode, registering):
        log = {"start": millis(), "reads": [], "checks": []}
        active = True

        def load(route):
            require(route == page.path(), "Wrong path")
            stamp = public.read(client, page)
            log["reads"].append(stamp)
            return regular.reply(page, stamp)

        def consent(user):
            require(owner == user, "Grant mismatch")
            log["checks"].append([millis(), active])
            return active

        def event():
            nonlocal active
            require("event" not in log, "Already changed")
            log["event"] = millis()
            if kind in ("restore", "post"):
                log["restore"] = change(2)
            elif kind in ("revoke", "post_revoke"):
                active = False

        def queue():
            end = log["cart"]["finish"]
            require(millis() < end + 400, "Missed intervention")
            wait_until(end + 400)
            if not kind.startswith("post"):
                event()
            require(millis() < end + 800, "Late intervention")
            wait_until(end + 800)
            log["release"] = millis()

        def quote(lines, c):
            require(
                "cart" not in log
                and c == code.lower()
                and lines == s.lines(ids, 51, 52),
                "Unexpected cart",
            )
            report, log["cart"] = d.guest(
                client, seen, lines, owner.plan.watches, before
            )
            if mode == "late":
                queue()
            return report

        file = Path(folder) / f"{mode}.db"

        def run(fetch):
            options = {"fetch": fetch, "clock": millis, "permitted": consent}
            with closing(sqlite3.connect(file)) as db:
                if registering:
                    b.enroll(db, owner, **options)
                    return "enrolled", None
                return b.wake(db, owner, read_cart=quote, **options)

        [(status, item)] = wave.collect(
            page, (run,), clock=millis, permitted=lambda p: p == page, load=load
        )
        log.update(status=status, candidate=item, finish=millis())
        if registering:
            return log
        if mode == "early":
            queue()
        if kind.startswith("post"):
            event()
        permit = consent(owner)
        log["lane"] = regular.show(displays, [item] if permit and item else [], after)[
            "0"
        ]
        log["closed"] = millis()
        # Independent lab observer, after the device trace. Not an agent request.
        log["actual"] = regular.reference(
            client, seen, ids, start, log.get("restore", after)
        )
        count = client.count, len(log["checks"])

        def unexpected(*_):
            raise RuntimeError("Repeated fetch")

        log["repeat"], duplicate = run(unexpected)
        require(
            duplicate is None and count == (client.count, len(log["checks"])),
            "Duplicate",
        )
        if "restore" in log and mode == modes[0]:
            log["reset"] = change(0)
        return log

    with TemporaryDirectory() as folder:
        baseline = {m: phase(m, True) for m in modes}
        after = change(0)
        cases = {m: phase(m, False) for m in modes}
    revoke = public.permit(ask, client, code, False)
    drop = s.control(ask, client, "drop")
    print(
        kind,
        [(m, c["status"], len(c["reads"]), c["lane"]["ms"]) for m, c in cases.items()],
        flush=True,
    )
    return {
        "kind": kind,
        "before": before,
        "publish": publish,
        "start": start,
        "earlier": earlier,
        "baseline": baseline,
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
        rows = [
            trial(ask, client, ids, pages, displays, seen, i) for i in range(len(CASES))
        ]
        require(hashes == sources(), "Source drift")
        return {
            "writer": "wave-slot",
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
