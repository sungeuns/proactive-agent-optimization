"""Read ordinary price tables and a shipping-aware public feed, then check one joint cart."""

import gzip
import socket
import tempfile
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_firstbasket_cli as cli

from . import catch_renew_firstbasket_native_live as seller
from . import catch_renew_firstdesk_agent_live as previous

market, relay, tables = cli.market, cli.relay, cli.tables
main, need, now = previous.main, relay.need, previous.now
runtime, lab = seller.runtime, main.lab
MODES = ("price", "html", "proof", "skip", "flat")
SELECTED = [[0, 1], [2, 3], [4, 5], [6, 7, 8], [6, 9], [3, 5]]
LIMITS = [110000, 110000, 110000, 110000, 46000, 110000]


def design():
    end = [60000, 50000, 55000, 55000, 50000, 55000, 30000, 30000, 50000, 10000]
    result = []
    for j, changes in enumerate(({7: 30001}, {0: 59999, 2: 55001}, {8: 49999}, {})):
        prices = end.copy()
        stock = [True] * 10
        for i, p in changes.items():
            prices[i] = p
        if j == 1:
            stock[9] = False
        if j == 2:
            stock[0] = False
        result.append((prices, stock, 5001 if j == 2 else 5000))
    return result


def skus(i):
    return [f"INBOX-{k}" for k in SELECTED[i]]


def payload(doc, mode):
    if mode in ("price", "html"):
        text = tables.render(doc)
        return text.encode(), tables.parse(text)
    raw = relay.encode(relay.packet(doc, 0 if doc["to"] == 1 else 1))
    return raw, relay.decode(raw)


def sizes(raw):
    return [len(raw), len(gzip.compress(raw, compresslevel=6, mtime=0))]


def study(zone, ask, folder):
    def api(op, **args):
        return ask("firstinbox", op=op, **args)

    ids = api("seed", prices=[40000] * 10)["ids"]
    until = now() // 1000 + 180
    data = {
        "zone": zone,
        "versions": ask("versions"),
        "ids": ids,
        "until": until,
        "editions": [],
        "checks": [],
    }
    sessions = {mode: {"mode": mode, "transfers": [], "ops": []} for mode in MODES}
    order = MODES if zone == "UTC" else MODES[::-1]

    def read(raw=False):
        trace = api("products", **({"fields": cli.watch.cart.FIELDS} if raw else {}))
        response = trace.pop()
        rows = relay.feed.desk.native(response.encode())
        trace.append(relay.feed.desk.reduce_items(rows))
        return trace, response if raw else rows

    for j, (prices, stock, fee) in enumerate(design()):
        stamp = api(
            "commit", prices=prices, stock=stock, fee=fee, ttl=until + 1 - now() // 1000
        )
        trace, rows = read()
        seen = now()
        e = {"stamp": stamp, "seen": seen, "listing": trace, "witness": []}
        for i, slots in enumerate(SELECTED):
            entry = api("basket", key=i, slots=slots if not j else [])
            e["witness"].append(entry)
        for mode in order:
            if mode == "price" and j in (1, 2) or mode == "skip" and j == 1:
                continue
            path = folder / (mode + "-public")
            market.publish(
                path,
                lambda rows=rows: rows,
                5000 if mode == "flat" else fee,
                110000,
                lambda seen=seen: seen,
                "trial",
                "winter",
                until,
            )
            if j in (1, 2):
                continue
            source, _ = market.read(path)
            body, packet = payload(source, mode)
            group = sessions[mode]
            group["transfers"].append(sizes(body))
            file = folder / "packet"
            file.write_bytes(relay.encode(packet))
            for i in range(len(SELECTED)):
                extra = [] if j else ["--skus", *skus(i), "--limit", LIMITS[i]]
                event = previous.invoke(
                    folder,
                    "receive" if j else "start",
                    mode + str(i),
                    ["--file", file, *extra],
                )
                need(event["exit"] == 0)
                group["ops"].append(event)
            if mode == "proof" and not j:
                for key in ("race", "cancel"):
                    event = previous.invoke(
                        folder,
                        "start",
                        key,
                        ["--file", file, "--skus", *skus(0), "--limit", 110000],
                    )
                    need(event["exit"] == 0)
                    data[key] = [event]
                data["cancel"].append(previous.invoke(folder, "cancel", "cancel"))
            if mode == "proof" and j:
                for key in ("race", "cancel"):
                    data[key].append(
                        previous.invoke(folder, "receive", key, ["--file", file])
                    )
        e["end"] = now()
        data["editions"].append(e)

    def review(mode, i, key, fault=None):
        def answer(call, req):
            op = call["op"]
            if op in ("products", "cart"):
                need(
                    req
                    == {
                        "shop": "trial",
                        "series": "winter",
                        "path": cli.watch.cart.path()
                        if op == "products"
                        else cli.watch.cart.CART,
                    }
                )
                if op == "products":
                    trace, raw = read(True)
                    if fault == "beforeCart":
                        api("rates", fee=5000, threshold=110001)
                else:
                    trace = api(
                        "basket", key=5 if fault == "wrong" else i, slots=[], raw=True
                    )
                    raw = trace.pop()
                    if fault == "afterCart":
                        api("rates", fee=5000, threshold=110001)
                call.update(end=now(), trace=trace)
                return raw
            if op == "lookup":
                saved = lab.screen({"lookup": req["ticket"]})
                call["receipt"] = saved
                return saved | {"ticket": req["ticket"]} if saved else None
            need(op == "show" and req["skus"] == skus(i))
            card = lab.screen(
                req | {"key": str(i), "mode": mode, "until": req["before_ms"]}
            )
            call.update(
                card=card,
                reason=req["reason"],
                before=req["before_ms"],
                checkStart=req["before_ms"] - 2500,
            )
            if fault == "lost":
                return "interrupt"
            return {k: req[k] for k in ("ticket", "seq", "skus", "reason", "total")} | {
                "shown_ms": card["shown"]
            }

        event = previous.invoke(folder, "review", key, bridge=answer)
        need(event["exit"] == {"wrong": 2, "lost": -9, "beforeCart": 2}.get(fault, 0))
        return event

    data["cancel"].append(review("proof", 0, "cancel"))
    for mode in order:
        need(lab.screen({"reset": True}))
        group = sessions[mode]
        for i in range(len(SELECTED)):
            key = mode + str(i)
            if mode == "proof" and not i:
                for fault in ("wrong", "lost", None):
                    group["ops"].append(review(mode, i, key, fault))
            group["ops"].append(review(mode, i, key))
        data["checks"].append(group)
    need(lab.screen({"reset": True}))
    data["race"].append(review("proof", 0, "race", "beforeCart"))
    api("rates", fee=5000, threshold=110000)
    data["race"].append(review("proof", 0, "race", "afterCart"))
    data["post"] = api("basket", key=0, slots=[])
    data["orders"] = api("end")[0]
    need(now() < until * 1000 and data["orders"] == 0)
    return data


def measure(zone):
    need(socket.if_nameindex() == [(1, "lo")] and Path.cwd() == Path("/lab"))
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        seller.prepare(folder)
        with (
            patch.object(previous, "cli", cli),
            patch.object(runtime, "HERE", folder),
            runtime.store(zone, bytecode=True) as ask,
        ):
            return study(zone, ask, folder)


if __name__ == "__main__":
    for tz in ("UTC", "Asia/Seoul"):
        lab.emit({"finished": measure(tz)})
