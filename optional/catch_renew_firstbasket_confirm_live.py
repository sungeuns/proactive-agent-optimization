"""Stop and reopen an actual private CLI process for every action on a native shop."""

import json
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_firstbasket_confirm as cli

from . import catch_renew_firstbasket_live as base

seller, lab, runtime = base.seller, base.lab, base.runtime
need, now = base.need, base.now
basket, cart = base.relay, cli.watch.cart
CASES = (
    ("review", "steady"),
    ("review", "between"),
    ("review", "queued"),
    ("confirm", "steady"),
    ("confirm", "between"),
    ("confirm", "queued"),
    ("confirm", "last"),
)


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
            if op in ("review", "confirm"):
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


def study(zone, ask, folder):
    def api(op, **args):
        return ask("firstinbox", op=op, **args)

    def threshold(n):
        need(api("rates", fee=5000, threshold=n) == [5000, n])

    def listing():
        r = api("products", fields=cart.FIELDS)
        raw = r.pop()
        r.append(basket.feed.desk.reduce_items(basket.feed.desk.native(raw.encode())))
        return r, raw

    def get():
        v = api("basket", key=0, slots=[], raw=True)
        raw = v.pop()
        return v, raw

    ids = api("seed", prices=[60000, 50000])["ids"]
    data = {
        "ids": ids,
        "versions": ask("versions"),
        "zone": zone,
        "events": [],
        "cases": [],
    }
    until = now() // 1000 + 120
    data["until"] = until
    doc = None
    board = folder / "board"
    for j, p in enumerate([60000, 59999, 60000]):
        stamp = api(
            "commit",
            prices=[p, 50000],
            stock=[True] * 2,
            fee=5000,
            ttl=until + 1 - now() // 1000,
        )
        trace, raw = listing()
        t = now()
        doc = basket.observe(
            doc,
            basket.feed.desk.native(raw.encode()),
            5000,
            110000,
            t // 1000,
            "trial",
            "winter",
            until,
        )
        board.write_bytes(basket.encode(doc))
        record = {
            "stamp": stamp,
            "listing": trace,
            "when": t,
            "witness": api("basket", key=0, slots=[0, 1] if not j else []),
            "clients": [],
        }
        if j != 1:
            for op, fault in CASES:
                args = ["--file", board]
                if not j:
                    args.extend(["--skus", *base.skus(0), "--limit", 110000])
                entry = invoke(folder, "receive" if j else "start", op + fault, args)
                need(entry["exit"] == 0)
                record["clients"].append(entry)
        record["end"] = now()
        data["events"].append(record)

    def scenario(op, fault):
        need(lab.screen({"reset": True}))
        threshold(110000)

        def bridge(call, fields):
            kind = call["op"]
            if kind == "show":
                card = lab.screen(
                    fields | {"mode": "proof", "key": "0", "until": fields["before_ms"]}
                )
                call.update(
                    card=card, reason=fields["reason"], before=fields["before_ms"]
                )
                return {
                    k: fields[k] for k in ("ticket", "skus", "reason", "total", "seq")
                } | {"shown_ms": card["shown"]}
            need(
                fields
                == {
                    "shop": "trial",
                    "series": "winter",
                    "path": cart.path() if kind == "products" else cart.CART,
                }
            )
            need(kind in ("products", "cart", "final_cart"))
            info, raw = listing() if kind == "products" else get()
            call.update(trace=info, obtained=now())
            if (fault, kind) in (
                ("between", "products"),
                ("queued", "cart"),
                ("last", "final_cart"),
            ):
                threshold(110001)
                call["changed"] = now()
            call["end"] = now()
            return raw

        event = invoke(folder, op, op + fault, bridge=bridge)
        need(
            event["exit"]
            == (2 if fault == "between" or (op, fault) == ("confirm", "queued") else 0)
        )
        event["truth"] = get()[0]
        data["cases"].append(event)

    for op, fault in CASES if zone == "UTC" else CASES[::-1]:
        scenario(op, fault)
    data["orders"] = api("end")[0]
    need(data["orders"] == 0 and now() < until * 1000)
    return data


def measure(zone):
    need(socket.if_nameindex() == [(1, "lo")] and Path.cwd() == Path("/lab"))
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        seller.prepare(folder)
        with (
            patch.object(runtime, "HERE", folder),
            runtime.store(zone, bytecode=True) as ask,
        ):
            return study(zone, ask, folder)


if __name__ == "__main__":
    for tz in ("UTC", "Asia/Seoul"):
        lab.emit({"finished": measure(tz)})
