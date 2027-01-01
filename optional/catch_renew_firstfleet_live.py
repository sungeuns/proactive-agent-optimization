"""Private carts from WooCommerce, public batches over HTTP and Chromium receipts."""

import socket
import tempfile
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_firstfleet as fleet
from tools import offerwatch_renew_firstfleet_http as http

from . import catch_renew_firstfleet_seller_live as seller
from . import catch_renew_firstwindow_live as lab

public, app, need = fleet.public, fleet.app, fleet.need
runtime, now = seller.runtime, lab.now
SHOP = "trial"
ROSTER = ["INBOX-" + str(i) for i in range(8)]
MODES = {
    "price": ("price", 8),
    "html": ("html", 8),
    "json": ("json", 8),
    "pairs": ("json", 2),
    "single": ("json", 1),
}


def design():
    low = [95000] * 8
    return [
        ("before", [95001] * 8, 5000, False),
        ("enroll", low, 5000, False),
        ("visible", [95001, *low[1:]], 5000, True),
        (
            "price",
            [95001, 95000, 95001, 95000, 95001, 95000, 95001, 95001],
            5000,
            False,
        ),
        (
            "shipping",
            [94999, 95000, 94999, 94999, 95000, 94999, 95000, 95000],
            5001,
            False,
        ),
        ("return", [95000] * 4 + [95001] + [95000] * 3, 5000, True),
        ("more", low[:5] + [95001] + low[6:], 5000, False),
        ("again", low, 5000, True),
    ]


def study(ask, zone, folder, origin):
    def api(op, **args):
        return ask("firstinbox", op=op, **args)

    need(lab.screen({"reset": True}))
    modes = list(MODES)
    if zone != "UTC":
        modes.reverse()
    store = {"zone": zone, "versions": ask("versions"), "editions": [], "checks": []}
    need(len(api("seed", prices=[95000] * 8)["ids"]) == 8)
    for mode in modes:
        style, size = MODES[mode]
        fleet.start(folder / mode, SHOP, ROSTER, size, style)

    def poll(step, items):
        for mode in modes:
            _style, size = MODES[mode]
            origin.hint = public.groups(SHOP, items, size)
            entry = {
                "mode": mode,
                "step": step,
                "begin": now(),
                "pages": [],
                "calls": [],
            }

            def fetch(k, g, tag, entry=entry):
                reply, cost = http.get(folder / "p.sock", k, tag, g)
                entry["pages"].append([g, reply["status"], reply["etag"], cost])
                return reply

            def client(op, key, data, entry=entry, mode=mode):
                slot = int(key[1:])
                call = {"op": op, "key": key, "begin": now()}
                entry["calls"].append(call)
                if op == "cart":
                    need(data["sku"] == ROSTER[slot])
                    trace = api(
                        "return",
                        slot=3 if slot == 1 and step == "return" else slot,
                        raw=True,
                    )
                    body = trace.pop().encode()
                    call.update(trace=trace, end=now())
                    return body, call["end"]
                if op == "lookup":
                    answer = lab.screen({"lookup": data["ticket"]})
                else:
                    need(op == "show" and data["sku"] == ROSTER[slot] and key[0] == "a")
                    card = lab.screen(
                        data
                        | {"mode": mode, "key": str(slot), "until": data["before_ms"]}
                    )
                    call["card"] = card
                    answer = {
                        "seq": data["seq"],
                        "total": data["total"],
                        "shown_ms": card["shown"],
                    }
                    if slot == 2:
                        call["lost"] = True
                        return None
                call["answer"] = answer
                return answer | {"ticket": data["ticket"]} if answer else None

            entry.update(
                results=fleet.tick(folder / mode, fetch, client, now), end=now()
            )
            store["checks"].append(entry)

    for name, prices, fee, visible in design():
        rows = api("commit", prices=prices, fee=fee, ttl=35)
        items = api("export")
        rec = {
            "name": name,
            "rows": rows,
            "public": items,
            "truth": [api("fresh", slot=i) for i in range(8)],
        }
        store["editions"].append(rec)
        if name == "enroll":
            rec["prime"] = []
            for i, sku in enumerate(ROSTER[:7]):
                trace = api("prime", slot=i, raw=True)
                body = trace.pop().encode()
                rec["prime"].append(trace)
                q = fleet.cart.extract(body, SHOP, sku, now(), now())
                for mode in modes:
                    for letter, limit in zip("ab" if i < 6 else "a", (100000, 100001)):
                        watch = {
                            "shop": SHOP,
                            "sku": sku,
                            "limit": limit,
                            "enabled": True,
                            "until": rows[i][1] + 300,
                        }
                        fleet.register(folder / mode, letter + str(i), watch, q, now())
                    if i == 6:
                        fleet.cancel(folder / mode, "a6")
            poll("start", items)
            poll("repeat", items)
        if visible:
            poll(name, items)
            if name in ("return", "again"):
                poll(name + "Retry", items)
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
