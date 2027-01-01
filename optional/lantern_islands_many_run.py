"""Matched private watches using two dynamic pages and a refreshed static page."""

import sqlite3
from contextlib import ExitStack, closing
from dataclasses import asdict
from types import SimpleNamespace
from unittest.mock import patch

from tools import lantern_islands_many as many

from . import lantern_islands_run as x
from . import lantern_return_group_run as g
from .lantern_islands_run import agent, e, millis, r, require, shop

PLAN = "research/lantern-islands-many-plan.ko.md"
CASES = (
    (20, ("each", "old", "bulk", "static")),
    (20, ("static", "bulk", "old", "each")),
    (100, ("old", "bulk", "static")),
    (20, ("partial",)),
)


def sources():
    return (
        x.sources()
        | g.sources()
        | {
            f: e.sha(f)
            for f in (
                PLAN,
                "tools/lantern_islands_many.py",
                "optional/lantern_islands_many_run.py",
            )
        }
    )


def page_for(paths, mode):
    return (
        paths[0]
        if mode == "static"
        else paths[1]
        if mode in ("each", "old")
        else paths[2]
    )


def setup_group(stack, subjects, page, baseline):
    entries = []
    for watch in subjects:
        db = stack.enter_context(closing(sqlite3.connect(":memory:")))
        agent.enroll(
            db,
            watch,
            page,
            marked=True,
            digest=True,
            clock=millis,
            permitted=lambda marked, *, digest, partial: marked and digest and partial,
            fetch=lambda path: (page.merchant, path, True, baseline["data"]),
        )
        entries.append((db, watch))
    return tuple(entries)


def together(entries, page, *, permitted, **options):
    def allow(watch, *, marked, digest, partial, shared):
        return marked and digest and partial and shared and permitted(watch)

    return many.wake_many(entries, page, permitted=allow, **options)


def changed(bg, update):
    rows = bg["rows"].copy()
    rows[30] = update["rows"][0]
    return {"rows": rows}


def trial(ask, client, bg, ids, paths, n, modes):
    static, old, new = paths
    offer = bg["rows"][30]
    require(offer["members"] == [ids[30]], "Pairing")
    initial = e.fetch(client, static, "item")
    subjects = g.watches(ids, initial, n)
    stage = x.command(ask, client, "static", html=e.body(ids, bg, None, 1))
    pages = {
        "static": x.read(client, static),
        "old": x.read(client, old),
        "bulk": x.read(client, new),
    }
    with ExitStack() as stack:
        entries = {}
        for mode in modes:
            if mode in ("bulk", "partial"):
                entries[mode] = setup_group(stack, subjects, new, pages["bulk"])
            else:
                entries[mode] = g.enroll(
                    stack,
                    subjects,
                    page_for(paths, mode),
                    pages["static" if mode == "static" else "old"],
                )
        update = e.post(
            ask, client, lists=[[ids[30], ids[220]]], prior=offer["code"], denied=False
        )
        fault = stop = saved = None
        if "partial" in modes:
            fault = r.control(ask, client, "probe", case="email")
            stop = x.read(client, old)
            require(r.content(stop) == r.MARKER, "Unexpected legacy page")
        else:
            saved = x.command(
                ask, client, "static", html=e.body(ids, changed(bg, update), None, 1)
            )
        arms = {}
        for name in modes:
            if name in ("bulk", "partial"):
                with patch.object(g, "group", SimpleNamespace(wake_many=together)):
                    arm = g.observe(entries[name], new, client, offer, True)
            else:
                arm = g.observe(
                    entries[name], page_for(paths, name), client, offer, name != "each"
                )
            arms[name] = arm
            print(n, name, arm["finish"] - arm["start"], flush=True)
    repair = r.control(ask, client, "probe", case="clear-email") if fault else None
    reset = e.post(ask, client, lists=[[ids[30]]], prior=offer["code"], denied=False)
    return {
        "n": n,
        "order": list(modes),
        "initial": initial,
        "stage": stage,
        "enroll": pages,
        "current": update,
        "fault": fault,
        "stop": stop,
        "saved": saved,
        "arms": arms,
        "repair": repair,
        "reset": reset,
    }


def measure():
    hashes = sources()
    lens = e.sizes()
    with (
        patch.object(shop, "router", x.router),
        shop.shop() as (ask, versions, client, setup),
    ):
        ids = setup["ids"]
        paths = x.pages(ask, client)
        background = e.post(ask, client, lists=e.allocation(ids, lens), denied=False)
        approved = x.approve(ask, client, background)
        build = x.command(ask, client, "build")
        print("ready", flush=True)
        rows = [trial(ask, client, background, ids, paths, *case) for case in CASES]
        require(hashes == sources(), "Changed sources")
        return {
            "writer": "islands-many",
            "versions": versions,
            "setup": setup,
            "pages": [asdict(p) for p in paths],
            "background": background,
            "approved": approved,
            "build": build,
            "requests": client.count,
            "orders": ask("orders")["count"],
            "sources": hashes,
            "rows": rows,
        }


if __name__ == "__main__":
    e.prior.res.exp.clock.keep(measure())
