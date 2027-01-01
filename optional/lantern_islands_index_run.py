"""Compare parsing once against parsing the same real response per watch."""

from contextlib import ExitStack
from dataclasses import asdict
from types import SimpleNamespace
from unittest.mock import patch

from tools import lantern_islands_index as index

from . import lantern_islands_many_run as m
from .lantern_islands_many_run import e, g, require, shop, x

PLAN = "research/lantern-islands-index-plan.ko.md"
SMALL = ("each", "old", "bulk", "indexed", "static")
LARGE = SMALL[1:]
CASES = (
    (20, SMALL),
    (100, LARGE),
    (100, LARGE[::-1]),
    (20, SMALL[::-1]),
    (100, ("partial",)),
)


def sources():
    return m.sources() | {
        p: e.sha(p)
        for p in (
            PLAN,
            "tools/lantern_islands_index.py",
            "optional/lantern_islands_index_run.py",
        )
    }


def normalize(data):
    body = data["content"]["rendered"]
    require(body.endswith("</ul>\n"), "Unexpected static serializer")
    return {**data, "content": {**data["content"], "rendered": body[:-1]}}


def indexed(entries, page, *, fetch, permitted, **options):
    def read(path):
        merchant, url, fresh, data = fetch(path)
        if page.slug == "ow-public":
            data = normalize(data)
        return merchant, url, fresh, data

    def allow(watch, *, marked, digest, partial, shared):
        return marked and digest and partial and shared and permitted(watch)

    return index.wake_many(entries, page, fetch=read, permitted=allow, **options)


def compare(ask, client, bg, ids, paths, n, modes):
    if modes == ("partial",):
        with patch.object(m, "many", index):
            return m.trial(ask, client, bg, ids, paths, n, modes)
    static, old, new = paths
    offer = bg["rows"][30]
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
            if mode == "static":
                entries[mode] = m.setup_group(
                    stack,
                    subjects,
                    static,
                    {"data": normalize(pages["static"]["data"])},
                )
            elif mode in ("indexed", "bulk"):
                entries[mode] = m.setup_group(stack, subjects, new, pages["bulk"])
            else:
                entries[mode] = g.enroll(stack, subjects, old, pages["old"])
        update = e.post(
            ask, client, lists=[[ids[30], ids[220]]], prior=offer["code"], denied=False
        )
        saved = x.command(
            ask, client, "static", html=e.body(ids, m.changed(bg, update), None, 1)
        )
        arms = {}
        for mode in modes:
            module = (
                SimpleNamespace(wake_many=indexed if mode != "bulk" else m.together)
                if mode in ("bulk", "indexed", "static")
                else g.group
            )
            with patch.object(g, "group", module):
                arm = g.observe(
                    entries[mode],
                    m.page_for(paths, mode),
                    client,
                    offer,
                    mode != "each",
                )
            arms[mode] = arm
            print(n, mode, arm["finish"] - arm["start"], flush=True)
    reset = e.post(ask, client, lists=[[ids[30]]], prior=offer["code"], denied=False)
    return {
        "n": n,
        "order": list(modes),
        "initial": initial,
        "stage": stage,
        "enroll": pages,
        "current": update,
        "fault": None,
        "stop": None,
        "saved": saved,
        "arms": arms,
        "repair": None,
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
        rows = [compare(ask, client, background, ids, paths, *case) for case in CASES]
        require(hashes == sources(), "Changed sources")
        return {
            "writer": "islands-index",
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
