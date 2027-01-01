"""Real WooCommerce publishing, a late listing, local recovery, current cart and screen."""

import gzip
import socket
import tempfile
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_firstrelay_cli as cli
from tools import offerwatch_renew_firstrelay_pack as compression

from . import catch_renew_firstdesk_agent_live as previous

market, relay, tables = cli.market, cli.relay, cli.tables
main, need, now = previous.main, relay.need, previous.now
seller, runtime, lab = main.seller, main.runtime, main.lab
MODES = ("price", "html", "proof", "awake", "skip")
VISIBILITY = """
if ($op==='visibility') {
    $ids=get_option('ow_ib_ids');
    $p=wc_get_product($ids[4]);
    $p->set_status($input['publish']?'publish':'draft');
    ib_ok($p->save()===$ids[4]);
    ow_reply([get_post_status($ids[4])]);
}
"""


def design():
    data = main.design()
    data[0][0][5] = 95001
    data[1][0][4] = 95001
    data[2][1][4] = False
    data[3][0][5] = 95000
    return data


def payloads(doc, mode):
    """Count the initial and all return-time reads, before and after gzip."""
    if mode in ("price", "html"):
        bodies = [tables.render(relay.cut(doc, j)).encode() for j in (1, doc["to"])]
        return [(raw, tables.parse(raw.decode())) for raw in bodies]
    packets = [relay.cut(doc, 1)]
    if mode == "awake":
        packets.extend(
            relay.packet(relay.cut(doc, j), j - 1) for j in range(2, doc["to"] + 1)
        )
    else:
        packets.append(relay.packet(doc, 1))
    return [(relay.encode(p), relay.decode(relay.encode(p))) for p in packets]


def size(raw):
    return [len(raw), len(gzip.compress(raw, compresslevel=9, mtime=0))]


def study(ask, zone, folder):
    def api(op, **args):
        return ask("firstinbox", op=op, **args)

    ids = api("seed", prices=[95000] * 8)["ids"]
    result = {
        "zone": zone,
        "ids": ids,
        "versions": ask("versions"),
        "editions": [],
        "checks": [],
    }
    until = now() // 1000 + 120
    result["until"] = until
    paths = {k: folder / (k + "-public") for k in ("price", "proof", "skip")}

    sessions = {mode: [] for mode in MODES}
    transfers = {mode: [] for mode in MODES}

    def synchronize(mode):
        data, _ = market.read(paths.get(mode, paths["proof"]))
        initial = data["to"] == 1
        if mode in ("price", "html"):
            body = tables.render(data).encode()
            doc = tables.parse(body.decode())
        else:
            cursor = data["to"] - 1 if mode == "awake" else int(not initial)
            body = relay.encode(relay.packet(data, cursor))
            doc = relay.decode(body)
            if mode == "proof":
                encoded = compression.write(data, cursor)
                old = cli.watch.load(folder / mode)["board"] if not initial else None
                need(compression.read(encoded, old) == data)
                result.setdefault("packed", []).append(len(encoded))
        transfers[mode].append(size(body))
        file = folder / "packet"
        file.write_bytes(relay.encode(doc))
        extra = ["--prefix", "INBOX-", "--limit", 100000] if initial else []
        event = previous.invoke(
            folder, "start" if initial else "receive", mode, ["--file", file, *extra]
        )
        need(event["exit"] == 0)
        sessions[mode].append(event)

    def listing():
        trace = api("products")
        raw = trace.pop()
        trace.append(relay.desk.reduce_items(relay.desk.native(raw.encode())))
        return trace, raw

    for j, (prices, stock, fee) in enumerate(design()):
        if j < 2:
            need(api("visibility", publish=bool(j)) == [("publish" if j else "draft")])
        stamp = api(
            "commit", prices=prices, stock=stock, fee=fee, ttl=until + 1 - now() // 1000
        )
        trace, raw = listing()
        seen = now()
        record = {
            "stamp": stamp,
            "seen": seen,
            "products": trace,
            "size": size(raw.encode()),
            "witness": [],
        }
        need(len(trace[-1]) == (8 if j else 7))
        for mode, path in paths.items():
            if mode == "price" and j in (1, 2) or mode == "skip" and j == 1:
                continue
            market.publish(
                path,
                lambda raw=raw: relay.desk.native(raw.encode()),
                fee,
                lambda seen=seen: seen,
                "trial",
                "winter",
                until,
            )
        for i in range(8):
            if not j and i == 4:
                continue
            op = (
                "prime"
                if not j or (j == 1 and i == 4)
                else ("fresh" if stock[i] else "return")
            )
            record["witness"].append(api(op, slot=i))
        for label in MODES:
            if j in (0, 3) or label == "awake":
                synchronize(label)
        record["end"] = now()
        result["editions"].append(record)

    for mode in MODES if zone == "UTC" else MODES[::-1]:
        need(lab.screen({"reset": True}))
        ops = sessions[mode]
        stats = transfers[mode]
        choices = ops[-1]["result"]["candidates"]

        def run(i, fault=None, mode=mode, ops=ops):
            def answer(call, request):
                op = call["op"]
                if op in ("products", "cart"):
                    need(
                        request
                        == {
                            "shop": "trial",
                            "series": "winter",
                            "id": ids[i],
                            "sku": main.ROSTER[i],
                        }
                    )
                    if op == "products":
                        info, raw = listing()
                    else:
                        info = api(
                            "return", slot=2 if fault == "wrong" else i, raw=True
                        )
                        raw = info.pop()
                    call.update(end=now(), trace=info)
                    return raw
                if op == "lookup":
                    saved = lab.screen({"lookup": request["ticket"]})
                    call["receipt"] = saved
                    return saved | {"ticket": request["ticket"]} if saved else None
                need(op == "show")
                card = lab.screen(
                    request
                    | {"mode": mode, "key": str(i), "until": request["before_ms"]}
                )
                call.update(
                    card=card, reason=request["reason"], before=request["before_ms"]
                )
                if fault == "lost":
                    return "interrupt"
                return {
                    k: request[k] for k in ("sku", "ticket", "reason", "seq", "total")
                } | {"shown_ms": card["shown"]}

            event = previous.invoke(
                folder, "review", mode, ["--sku", main.ROSTER[i]], answer
            )
            need(event["exit"] == {"wrong": 2, "lost": -9}.get(fault, 0))
            ops.append(event)

        for sku in sorted(choices):
            i = int(sku[-1])
            if mode == "proof" and i == 0:
                run(i, "wrong")
            if mode == "proof" and i == 4:
                run(i, "lost")
            run(i)
        run(2)
        run(6)
        if mode == "proof":
            run(4)
        result["checks"].append({"mode": mode, "transfers": stats, "ops": ops})
        need(now() < until * 1000)
    result["orders"] = api("end")[0]
    return result


def measure(zone):
    need(socket.if_nameindex() == [(1, "lo")] and Path.cwd() == Path("/lab"))
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        seller.prepare(folder)
        source = folder / "store.php"
        marker = "$op=$input['op'];"
        need(source.read_text().count(marker) == 1)
        source.write_text(source.read_text().replace(marker, marker + VISIBILITY))
        with (
            patch.object(previous, "cli", cli),
            patch.object(runtime, "HERE", folder),
            runtime.store(zone, bytecode=True) as ask,
        ):
            return study(ask, zone, folder)


if __name__ == "__main__":
    for tz in ("UTC", "Asia/Seoul"):
        lab.emit({"finished": measure(tz)})
