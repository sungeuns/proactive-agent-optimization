"""Two isolated WooCommerce rosters, native guest cart checks and visible reason labels."""

import socket
import tempfile
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_firststock as agent
from tools import offerwatch_renew_firststock_http as http

from . import catch_renew_firststock_seller_live as seller
from . import catch_renew_firstwindow_live as lab

runtime, now = seller.runtime, lab.now
public, fleet, app, need = agent.public, agent.fleet, agent.app, agent.need
MODES = list(public.MEDIA)
SHOP = "trial"
ROSTER = ["INBOX-" + str(i) for i in range(8)]


def design():
    return [
        ("anchor", [95000] * 4 + [95001] + [95000] * 3, [True] * 8, 5000),
        (
            "gap",
            [95000, 100000, 100000, 100000, 94999, 95000, 95000, 94999],
            [True, False, None, False, True, True, True, True],
            5001,
        ),
        (
            "later",
            [95000, 95000, 100000, 95001, 95000, 95001, 95000, 100000],
            [True, True, None, True, True, True, True, False],
            5000,
        ),
        ("back", [95000] * 5 + [95001, 95000, 95000], [True] * 6 + [False, None], 5000),
    ]


def study(ask, zone, folder, origin):
    def api(op, **opts):
        return ask("firstinbox", op=op, **opts)

    modes = MODES if zone == "UTC" else MODES[::-1]
    need(lab.screen({"reset": True}))
    store = {"zone": zone, "versions": ask("versions"), "editions": [], "checks": []}
    need(len(api("seed", prices=[95000] * 8)["ids"]) == 8)
    for mode in modes:
        agent.start(folder / mode, SHOP, ROSTER, mode)

    def one(step, mode):
        entry = {"step": step, "mode": mode, "begin": now(), "calls": []}

        def fetch(k, tag):
            need(k == mode and "page" not in entry)
            resp, count = http.get(folder / "p.sock", k, tag)
            entry["page"] = [resp["status"], resp["etag"], count]
            return resp

        def client(op, key, data):
            i = int(key[1:])
            call = {"op": op, "key": key, "begin": now()}
            entry["calls"].append(call)
            if op == "cart":
                need(data == {"sku": ROSTER[i]})
                slot = 2 if step == "back" and i == 0 else i
                trace = api("return", slot=slot, raw=True)
                raw = trace.pop().encode()
                call.update(trace=trace, end=now())
                return raw, call["end"]
            if op == "lookup":
                answer = lab.screen({"lookup": data["ticket"]})
            else:
                need(op == "show" and key[0] == "a" and data["sku"] == ROSTER[i])
                card = lab.screen(
                    data | {"mode": mode, "key": str(i), "until": data["before_ms"]}
                )
                call.update(card=card, reason=data["reason"])
                answer = {k: data[k] for k in ("seq", "sku", "reason", "total")} | {
                    "shown_ms": card["shown"]
                }
                if i == 3:
                    call["lost"] = True
                    return None
            call["answer"] = answer
            return answer | {"ticket": data["ticket"]} if answer else None

        entry.update(results=agent.tick(folder / mode, fetch, client, now), end=now())
        store["checks"].append(entry)

    def poll(step, items):
        origin.hint = {"0": public.catalog_page(SHOP, items)}
        for mode in modes:
            one(step, mode)

    for name, prices, stock, fee in design():
        rows = api("commit", prices=prices, fee=fee, stock=stock, ttl=40)
        items = api("export")
        need(len(rows) == len(items) == 8)
        rec = {"name": name, "rows": rows, "public": items}
        store["editions"].append(rec)
        if name == "anchor":
            rec["prime"] = []
            for i, sku in enumerate(ROSTER):
                tr = api("prime", slot=i, raw=True)
                raw = tr.pop().encode()
                rec["prime"].append(tr)
                q = fleet.cart.extract(raw, SHOP, sku, now(), now())
                watch = {
                    "shop": SHOP,
                    "sku": sku,
                    "enabled": True,
                    "limit": 100000,
                    "until": rows[i][1] + 300,
                }
                for mode in modes:
                    path = folder / mode
                    agent.register(path, "a" + str(i), watch, "either", q, now())
                    if i in (0, 1):
                        agent.register(
                            path,
                            "b" + str(i),
                            watch,
                            "discount" if i == 1 else "restock",
                            q,
                            now(),
                        )
                    if i == 3:
                        agent.register(path, "c3", watch, "either", q, now())
                        agent.cancel(path, "c3")
                    if i == 0:
                        agent.register(
                            path, "d0", watch | {"limit": 100001}, "either", q, now()
                        )
            poll("start", items)
        rec["truth"] = [
            api("return" if state is False else "fresh", slot=i)
            for i, state in enumerate(stock)
        ]
        if name == "back":
            poll("back", items)
            poll("retry", items)
            poll("verify", items)
        rec["done"] = now()
        need(rec["done"] < rows[0][4] * 1000)
    store["orders"] = api("end")[0]
    return store


def measure(zone):
    need(socket.if_nameindex() == [(1, "lo")] and Path.cwd() == Path("/lab"))
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        seller.prepare(folder)
        with (
            patch.object(runtime, "HERE", folder),
            runtime.store(zone, bytecode=True) as ask,
            http.serve(folder / "p.sock") as origin,
        ):
            return study(ask, zone, folder, origin)


if __name__ == "__main__":
    for zone in ("UTC", "Asia/Seoul"):
        lab.emit({"finished": measure(zone)})
