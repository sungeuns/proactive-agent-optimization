"""Stop and reopen an actual private CLI process for every action on a native shop."""

import json
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_firstdesk_cli as cli

from . import catch_renew_firstdesk_live as main

agent, cart, app, public = main.agent, main.cart, main.app, main.public
seller, lab, runtime = main.seller, main.lab, main.runtime
need, now = main.need, main.now


def invoke(folder, op, key, args=(), bridge=None):
    cmd = [
        sys.executable,
        "-B",
        "-S",
        "-m",
        cli.__name__,
        op,
        "--db",
        str(folder / key),
        *map(str, args),
    ]
    start = now()
    record = {"key": key, "op": op, "start": start, "calls": []}
    with subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    ) as p:
        try:
            if op == "review":
                for line in p.stdout:
                    msg = json.loads(line)
                    if "action" in msg:
                        record["result"] = msg
                        break
                    call = {"op": msg["request"], "start": now()}
                    record["calls"].append(call)
                    answer = bridge(call, msg["data"])
                    if answer == "interrupt":
                        p.kill()
                        break
                    p.stdin.write(
                        (answer if type(answer) is str else json.dumps(answer)).encode()
                        + b"\n"
                    )
                    p.stdin.flush()
                record["exit"] = p.wait(timeout=8)
            else:
                out, _ = p.communicate(timeout=8)
                record.update(
                    exit=p.returncode, result=json.loads(out) if out else None
                )
        finally:
            if p.poll() is None:
                p.kill()
    record["end"] = now()
    return record


def study(ask, zone, folder):
    def api(op, **opts):
        return ask("firstinbox", op=op, **opts)

    output = {"zone": zone, "versions": ask("versions"), "editions": [], "ops": []}
    path = folder / "public.json"
    need(lab.screen({"reset": True}))
    ids = api("seed", prices=[95000] * 8)["ids"]
    output["ids"] = ids
    selected = {
        "a0": "either",
        "a1": "restock",
        "a3": "either",
        "b1": "discount",
        "x3": "either",
        "q2": "either",
    }
    deadline = now() // 1000 + 100

    def run(op, key, args=(), fault=None):
        def bridge(call, data):
            i = int(key[-1])
            if call["op"] == "cart":
                need(data == {"id": ids[i], "shop": "desk", "sku": main.ROSTER[i]})
                trace = api("return", slot=2 if fault == "wrong" else i, raw=True)
                raw = trace.pop()
                call.update(trace=trace, end=now())
                return raw
            if call["op"] == "lookup":
                saved = lab.screen({"lookup": data["ticket"]})
                call["receipt"] = saved
                return saved | {"ticket": data["ticket"]} if saved else None
            need(call["op"] == "show")
            card = lab.screen(
                data | {"mode": "proof", "key": str(i), "until": data["before_ms"]}
            )
            call.update(card=card, reason=data["reason"], before=data["before_ms"])
            if fault == "lost":
                return "interrupt"
            return {k: data[k] for k in ("ticket", "sku", "reason", "total", "seq")} | {
                "shown_ms": card["shown"]
            }

        rec = invoke(folder, op, key, args, bridge)
        output["ops"].append(rec)
        need(rec["exit"] == {"wrong": 2, "lost": -9}.get(fault, 0))
        return rec

    for seq, (prices, stock, fee) in enumerate(main.design(), 1):
        # Use one verifiable campaign end for all CLI calls.
        stamp = api(
            "commit", prices=prices, stock=stock, fee=fee, ttl=deadline - now() // 1000
        )
        listing = api("products")
        raw = listing.pop().encode()
        path.write_bytes(raw)
        output["editions"].append(
            {
                "stamp": stamp,
                "listing": listing,
                "products": agent.reduce_items(agent.native(raw)),
            }
        )
        if seq == 1:
            deadline -= 2
            output["until"] = deadline
            output["prime"] = [api("prime", slot=i) for i in range(4)]
            for key, intent in selected.items():
                run(
                    "start",
                    key,
                    [
                        "--shop",
                        "desk",
                        "--file",
                        path,
                        "--until",
                        deadline,
                        "--sku",
                        main.ROSTER[int(key[-1])],
                        "--limit",
                        100000,
                        "--fee",
                        fee,
                        "--intent",
                        intent,
                    ],
                )
            run("cancel", "x3")
        else:
            for key in selected:
                run("step", key, ["--fee", fee])
    run("review", "a0", fault="wrong")
    run("review", "a0")
    run("review", "a0")
    run("review", "a1", fault="lost")
    run("review", "a1")
    run("review", "a1")
    run("review", "a3")
    run("review", "b1")
    run("review", "x3")
    run("review", "q2")
    for key in selected:
        private = (folder / key).read_bytes()
        need(
            not any(
                secret in private
                for secret in (
                    b"cart-token",
                    b"nonce",
                    b"shipping_address",
                    b"guest-0",
                    b"04524, Seoul",
                )
            )
        )
    output["orders"] = api("end")[0]
    need(now() < deadline * 1000)
    return output


def measure(zone):
    need(socket.if_nameindex() == [(1, "lo")] and Path.cwd() == Path("/lab"))
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        seller.prepare(folder)
        with (
            patch.object(runtime, "HERE", folder),
            runtime.store(zone, bytecode=True) as ask,
        ):
            return study(ask, zone, folder)


if __name__ == "__main__":
    for zone in ("UTC", "Asia/Seoul"):
        lab.emit({"finished": measure(zone)})
