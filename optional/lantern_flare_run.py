"""Measure two native Woo webhook topics and one seller-side trigger on an isolated host."""

import shutil
import sqlite3
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import lantern_flare as gate

from . import lantern_pledge_run as prior
from .lantern_pledge_run import b, d, e, guard, millis, r, require, s, scale, shop, x
from .woo import runtime

PHP = "optional/lantern_flare.php"
PLAN = "research/lantern-flare-plan.ko.md"
MODES = tuple(f"{fmt}_{path}" for path in gate.PATHS for fmt in ("html", "json"))
CASES = {
    "long": ({2: 0, 5: 2}, (2, 5)),
    "brief": ({2: 0, 3: 2}, (3,)),
    "fast": ({2: 0, 3: 2}, (2, 3)),
    "aligned": ({3: 0, 4: 2}, (4,)),
    "outage": ({2: 0, 5: 2}, (2, 5)),
    "gap": ({2: 0, 3: 2}, (2, 3)),
    "stale": ({2: 0, 3: 2}, (3,)),
    "unchanged": ({1: 2, 3: 2, 5: 2}, (1, 3, 5)),
    "revoked": ({2: 0, 4: 2}, (2, 4)),
    "reopen": ({2: 0, 3: 2, 4: 0, 5: 2}, (3, 5)),
}


def sources():
    return prior.sources() | {
        name: e.sha(name)
        for name in (
            PLAN,
            PHP,
            "tools/lantern_flare.py",
            "optional/lantern_flare_run.py",
        )
    }


def router(dest, source):
    path = s.router(dest, source)
    shutil.copyfile(
        s.lab.lab.ROOT / PHP, dest / "wordpress/wp-content/mu-plugins/lantern_flare.php"
    )
    return path


def log(client):
    return shop.store.read(client.metrics.with_name("flare.json"))


def command(ask, client, op):
    ask("versions", flare=op)
    return log(client)


def trial(ask, client, ids, pages, displays, seen, i, kind, folder):
    edits, jobs = CASES[kind]
    before = s.control(ask, client, "create", limit=2, members=s.CATALOG, seconds=30)
    code = before["code"]
    start = millis()
    watches = s.watches(ids, start, s.DESC, guard.PRICE)
    lines = s.lines(ids, 51, 52)
    source = before

    def reference():
        return d.guest(client, seen, lines, watches, source)[1]

    earlier = reference()

    def phase(key, tick):
        fmt, path = key.split("_", 1)
        page = pages[1 if fmt == "html" else 2]
        owner = b.Grant(d.agent.Plan(page, watches, fmt == "json", 1), fmt, "first", 5)
        rec = {"start": millis(), "checks": [], "reads": []}

        def fetch(route):
            require(route == page.path(), "Unbound page")
            data = r.read(client, page)
            rec["reads"].append(data)
            return s.raw(data, page)

        def consent(grant):
            require(owner == grant, "User mismatch")
            rec["checks"].append(millis())
            return not tick or tick.permitted

        def quote(basket, c):
            require(
                basket == lines and c == code.lower() and "cart" not in rec,
                "Wrong cart",
            )
            reply, rec["cart"] = d.guest(client, seen, lines, watches, source)
            return reply

        params = {"permitted": consent, "clock": millis, "fetch": fetch}
        with closing(sqlite3.connect(Path(folder) / f"{key}.db")) as db:
            if tick is None:
                b.enroll(db, owner, **params)
                status, candidate = "enrolled", None
            else:
                wake = gate.claim(db, path, tick)
                require(not gate.claim(db, path, tick), "Duplicate wake")
                if wake:
                    status, candidate = b.wake(db, owner, read_cart=quote, **params)
                    if status == "ready":
                        gate.stop(db)
                        rec["receipt"] = None
                        previous = client.count, len(rec["checks"])
                        rec["repeat"], other = b.wake(
                            db, owner, read_cart=quote, **params
                        )
                        require(
                            other is None
                            and (client.count, len(rec["checks"])) == previous,
                            "Repeated alert",
                        )
                else:
                    status, candidate = "idle", None
        rec.update(status=status, candidate=candidate, finish=millis())
        return rec

    shift = i % len(MODES)
    order = MODES[shift:] + MODES[:shift]
    baseline = {key: phase(key, None) for key in order}
    origin = millis()
    rounds = []
    for step in range(1, 6):
        target = origin + 5000 * (step - 1)
        prior.wait(target)
        entry = {"start": millis(), "edit": None, "signal": None, "probe": None}
        if step in edits:
            source = entry["edit"] = s.control(
                ask, client, "edit", limit=edits[step], members=s.CATALOG, code=code
            )
            entry["signal"] = log(client)
        lost = kind in ("outage", "gap") and step == 2
        action = "fail" if lost else "send" if step in jobs else "count"
        worker = entry["worker"] = command(ask, client, action)
        queued = action == "send" and any(
            m["topic"] == "action.woocommerce_update_coupon" for m in worker["events"]
        )
        opened = bool(
            entry["signal"]
            and any(
                m["changed"] and m["limit"] == 0 for m in entry["signal"]["updates"]
            )
        )
        if opened:
            entry["probe"] = reference()
        expanded = opened and not lost
        if kind == "stale":
            expanded = step == 3 and any(
                m["changed"] and m["limit"] == 0 for m in rounds[1]["signal"]["updates"]
            )
        tick = gate.Tick(step, queued, expanded, not (kind == "revoked" and step >= 2))
        entry["tick"] = asdict(tick)
        arms = entry["arms"] = {key: phase(key, tick) for key in order}
        decisions = {key: arms[key]["candidate"] for key in MODES}
        entry["lanes"] = None
        entry["closed"] = None
        if any(decisions.values()):

            def closed(entry=entry):
                entry["closed"] = millis()

            with patch.object(prior, "MODES", MODES):
                entry["lanes"] = prior.show(displays, decisions, source, closed)
        entry["finish"] = millis()
        rounds.append(entry)
        print(
            kind,
            step,
            action,
            [k for k, v in decisions.items() if v],
            entry["finish"] - target,
            flush=True,
        )
    drop = s.control(ask, client, "drop")
    require(drop["finish"] < before["end"] * 1000, "Coupon ended early")
    return {
        "kind": kind,
        "before": before,
        "start": start,
        "earlier": earlier,
        "baseline": baseline,
        "origin": origin,
        "rounds": rounds,
        "drop": drop,
    }


def measure():
    hashes = sources()
    database = runtime.database
    # Keep the display caches and the database's temporary tables away from
    # the quota-limited tmpfs. The lab socket stays inside the disposable site.
    root = s.lab.lab.ROOT / "artifacts"

    def screen_dir(*args, **params):
        if params.get("prefix") == "offer-screen-":
            params.update(dir=root, prefix="fx-")
        return TemporaryDirectory(*args, **params)

    def local_db(dest, base, exe, env):
        return database(dest, base, exe, env | {"TMPDIR": scratch})

    with (
        TemporaryDirectory(dir=root, prefix="flare-db-") as scratch,
        patch.object(runtime, "database", local_db),
        patch.object(shop, "router", router),
        shop.shop() as (ask, versions, client, setup),
        patch.object(d.run, "MODES", MODES),
        patch.object(d.run.native.tempfile, "TemporaryDirectory", screen_dir),
        d.run.desktops() as displays,
    ):
        ids = setup["ids"]
        pages = x.pages(ask, client)
        vary = s.control(ask, client, "vary")
        catalog = scale.catalog(client, ids)
        print(command(ask, client, "setup"), flush=True)
        seen = set()
        rows = []
        for i, kind in enumerate(CASES):
            with TemporaryDirectory() as folder:
                rows.append(
                    trial(ask, client, ids, pages, displays, seen, i, kind, folder)
                )
        require(hashes == sources(), "Source drift")
        return {
            "writer": "flare",
            "sources": hashes,
            "versions": versions,
            "setup": setup,
            "pages": [asdict(page) for page in pages],
            "vary": vary,
            "catalog": catalog,
            "rows": rows,
            "guests": len(seen),
            "requests": client.count,
            "orders": ask("orders")["count"],
        }


if __name__ == "__main__":
    e.prior.res.exp.clock.keep(measure())
