"""Fresh public reads for one owner's due watches. No cart or grant sharing."""

import sqlite3
from contextlib import ExitStack, closing
from dataclasses import replace
from unittest.mock import patch

from tools import lantern_return_group as group

from . import lantern_return_run as r
from .lantern_return_run import d, e, lab, millis, require, shop

PLAN = "research/lantern-return-group-plan.ko.md"
CASES = ((1, False), (10, True), (20, False), (20, True))


def sources():
    return r.sources() | {
        f: e.sha(f)
        for f in (
            PLAN,
            "tools/lantern_return_group.py",
            "tools/lantern_board_watch.py",
            "optional/lantern_return_group_run.py",
        )
    }


def watches(ids, item, n):
    watch = e.base.watch_for(item["data"], item["start"], {"kind": "add"})
    return tuple(
        replace(watch, item=ids[i], sku=f"TEA-{i + 1}") for i in range(50, 50 + n - 1)
    ) + (watch,)


def enroll(stack, subjects, page, baseline):
    entries = []
    for watch in subjects:
        db = stack.enter_context(closing(sqlite3.connect(":memory:")))
        group.agent.enroll(
            db,
            watch,
            page,
            marked=True,
            digest=True,
            clock=millis,
            permitted=lambda marked, *, digest: marked and digest,
            fetch=lambda path: (page.merchant, path, True, baseline["data"]),
        )
        entries.append((db, watch))
    return tuple(entries)


def observe(entries, page, client, offer, share):
    start = millis()
    reads = []
    carts = []

    def fetch(path):
        require(path == page.path(), "Path drift")
        log = r.read(client, page)
        reads.append(log)
        return page.merchant, path, True, log["data"]

    def guest(watch, code):
        require(
            not carts and watch.item == client.pid and code == offer["code"].lower(),
            "Wrong guest",
        )
        values = []
        original = client.fresh

        def capture(zone):
            result = original(zone)
            values.append(result[0])
            return result

        grant = {"start": watch.start, "until": watch.until, "zone": "KR"}
        with patch.object(client, "fresh", capture):
            carts.append(lab.quote(client, code.upper(), grant, offer["end"]))
        (cart,) = values
        return page.merchant, True, cart

    def wake(batch):
        return list(
            group.wake_many(
                batch,
                page,
                clock=millis,
                permitted=lambda w: w in allowed,
                fetch=fetch,
                read_cart=guest,
            )
        )

    allowed = {w for _, w in entries}
    outcomes = wake(entries) if share else [wake((entry,))[0] for entry in entries]
    finish = millis()
    require(
        len(carts) == 1
        and outcomes[-1][0] == "ready"
        and all(state == "existing" for state, _ in outcomes[:-1]),
        "Missing candidate",
    )
    repeat = wake((entries[-1],))
    require(
        repeat == [("spent", None)] and len(reads) == (1 if share else len(entries)),
        "Repeat exposure",
    )
    return {
        "start": start,
        "finish": finish,
        "reads": reads,
        "carts": carts,
        "outcomes": outcomes,
        "repeat": repeat,
        "closed": millis(),
    }


def measure():
    hashes = sources()
    lens = e.sizes()
    rows = []
    with (
        patch.object(shop, "router", r.router),
        shop.shop() as (ask, versions, client, setup),
    ):
        ids = setup["ids"]
        shop.clear(ask, client)
        install = r.control(ask, client, "setup")
        page = d.b.Page(**install["pages"][0])
        bg = e.post(ask, client, lists=e.allocation(ids, lens), denied=False)
        offer = bg["rows"][0]
        approved = r.control(
            ask, client, "approve", codes=[row["code"] for row in bg["rows"]]
        )
        print("ready", flush=True)
        for n, first in CASES:
            with ExitStack() as stack:
                reset = e.post(
                    ask, client, lists=[[ids[0]]], prior=offer["code"], denied=False
                )
                item = e.fetch(client, page, "item")
                subjects = watches(ids, item, n)
                baseline = r.read(client, page)
                entries = {
                    name: enroll(stack, subjects, page, baseline)
                    for name in ("each", "group")
                }
                current = e.post(
                    ask,
                    client,
                    lists=[[ids[0], ids[220]]],
                    prior=offer["code"],
                    denied=False,
                )
                arms = {}
                for name in ("group", "each") if first else ("each", "group"):
                    arms[name] = observe(
                        entries[name], page, client, offer, name == "group"
                    )
                    print(
                        n, name, arms[name]["finish"] - arms[name]["start"], flush=True
                    )
                rows.append(
                    {
                        "n": n,
                        "first": first,
                        "reset": reset,
                        "item": item,
                        "baseline": baseline,
                        "current": current,
                        "arms": arms,
                    }
                )
        require(hashes == sources(), "Changed sources")
        return {
            "writer": "return-group",
            "versions": versions,
            "setup": setup,
            "install": install,
            "sources": hashes,
            "background": bg,
            "approved": approved,
            "rows": rows,
            "requests": client.count,
            "orders": ask("orders")["count"],
        }


if __name__ == "__main__":
    e.prior.res.exp.clock.keep(measure())
