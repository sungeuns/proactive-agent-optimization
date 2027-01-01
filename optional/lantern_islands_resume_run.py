"""One policy, a changing expiry and per-watch private SQLite reopens."""

import shutil
import sqlite3
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import lantern_islands_run as x
from .lantern_islands_run import agent, e, lab, millis, require, shop

PHP = "optional/lantern_islands_resume.php"
PLAN = "research/lantern-islands-resume-plan.ko.md"
CASES = (1, 60)


def sources():
    return x.sources() | {
        k: e.sha(k) for k in (PLAN, PHP, "optional/lantern_islands_resume_run.py")
    }


def router(dest, source):
    path = x.router(dest, source)
    shutil.copyfile(
        lab.ROOT / PHP,
        dest / "wordpress/wp-content/mu-plugins/lantern_islands_resume.php",
    )
    return path


def shift(ask, client, delta):
    ask("versions", expiry_shift=delta)
    return shop.store.read(client.metrics.with_name("islands-expiry.json"))


def step(path, client, watch, page, row, initial=False):
    start = millis()
    reads = []
    carts = []

    def fetch(url):
        require(url == page.path() and not reads, "Repeated read")
        log = x.read(client, page)
        reads.append(log)
        return page.merchant, url, True, log["data"]

    def cart(code):
        require(code == row["code"].lower() and not carts, "Unbound cart")
        values = []
        original = client.fresh

        def capture(zone):
            result = original(zone)
            values.append(result[0])
            return result

        grant = {"start": watch.start, "until": watch.until, "zone": "KR"}
        with patch.object(client, "fresh", capture):
            carts.append(lab.quote(client, code.upper(), grant, row["end"]))
        (answer,) = values
        return page.merchant, True, answer

    options = {
        "fetch": fetch,
        "clock": millis,
        "marked": True,
        "permitted": lambda marked, *, digest, partial: marked and digest and partial,
    }
    with closing(sqlite3.connect(path)) as db:
        if initial:
            info = None
            try:
                agent.enroll(db, watch, page, **options)
                status = "enrolled"
            except ValueError:
                status = "refused"
        else:
            status, info = agent.wake(db, watch, page, read_cart=cart, **options)
    with closing(sqlite3.connect(path)) as db:
        if status == "refused":
            require(
                not list(
                    db.execute("SELECT name FROM sqlite_master WHERE type='table'")
                ),
                "Persisted partial baseline",
            )
            stored = None
        else:
            (record,) = db.execute("SELECT baseline IS NOT NULL,last,state FROM board")
            stored = list(record)
    return {
        "start": start,
        "finish": millis(),
        "status": status,
        "info": info,
        "reads": reads,
        "carts": carts,
        "stored": stored,
    }


def trial(ask, client, ids, bg, page, idx):
    offer = bg["rows"][idx]
    code, end = offer["code"], offer["end"]
    require(offer["members"] == [ids[idx]], "Unexpected scope")
    item = e.fetch(client, page, "item")
    watch = e.base.watch_for(item["data"], item["start"], {"kind": "add"})
    grant = {"start": watch.start, "until": watch.until, "zone": "KR"}
    with TemporaryDirectory() as folder:

        def observe(name, start=False):
            return step(Path(folder) / name, client, watch, page, offer, start)

        out = {"idx": idx, "item": item, "first": observe("first", True)}
        out["reference"] = lab.quote(client, code, grant, end)
        out["change"] = e.post(
            ask, client, lists=[[ids[idx], ids[220]]], prior=code, denied=False
        )
        out["truth"] = lab.quote(client, code, grant, end)
        out["existing"] = observe("existing", True)
        out["clear"] = x.command(ask, client, "clear")
        out["lost"] = observe("first")
        out["build"] = x.command(ask, client, "build")
        out["delay"] = shift(ask, client, 60)
        out["during"] = [observe("third", True), observe("first"), observe("existing")]
        out["repair"] = shift(ask, client, 0)
        out["after"] = [observe("first"), observe("existing"), observe("first")]
        out["reset"] = e.post(ask, client, lists=[[ids[idx]]], prior=code, denied=False)
        return out


def measure():
    fingerprint = sources()
    lens = e.sizes()
    with (
        patch.object(shop, "router", router),
        shop.shop() as (ask, versions, client, setup),
    ):
        ids = setup["ids"]
        page = x.pages(ask, client)[2]
        bg = e.post(ask, client, lists=e.allocation(ids, lens), denied=False)
        grant = x.approve(ask, client, bg)
        build = x.command(ask, client, "build")
        rows = []
        for i in CASES:
            row = trial(ask, client, ids, bg, page, i)
            rows.append(row)
            print(i, [a["status"] for a in row["during"] + row["after"]], flush=True)
        require(sources() == fingerprint, "Changed files")
        return {
            "writer": "islands-resume",
            "sources": fingerprint,
            "versions": versions,
            "setup": setup,
            "page": asdict(page),
            "background": bg,
            "approved": grant,
            "build": build,
            "rows": rows,
            "requests": client.count,
            "orders": ask("orders")["count"],
        }


if __name__ == "__main__":
    e.prior.res.exp.clock.keep(measure())
