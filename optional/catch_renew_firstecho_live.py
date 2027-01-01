"""Separate Python processes and SQLite watches, local HTTP and native guest carts."""

import json
import random
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_firstecho as echo
from tools import offerwatch_renew_firstecho_http as http

from . import catch_renew_firstwindow_live as lab

public, app, need = echo.public, echo.app, echo.need
seller, runtime, now = lab.seller, lab.runtime, lab.now
EXPORT = seller.PLUGIN.with_name("public.php")


def order(zone):
    return echo.MODES if zone == "UTC" else echo.MODES[::-1]


def cases(zone):
    one, low = lab.ONE, lab.LOW
    trials = [
        ("notified", [one], low),
        ("lastLost", [one], low),
        ("seenHigh", [one], low),
        ("price", [(95001, 5000)], low),
        ("quiet", [], low),
        ("shippingOffset", [lab.UP, lab.DOWN], low),
        ("stillOver", [lab.HIGH], one),
        ("failedRead", [one], low),
        ("lostAck", [one], low),
        ("expired", [one], low),
        ("later", [one], low),
        ("withdrawn", [one], low),
    ]
    random.Random(364 + int(zone == "UTC")).shuffle(trials)
    return trials


def process(db, cmd, handle):
    record = {"begin": now(), "calls": []}
    with subprocess.Popen(
        [sys.executable, "-B", "-S", "-m", echo.__name__, str(db)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as p:
        try:

            def send(data):
                p.stdin.write(echo.encode(data) + "\n")
                p.stdin.flush()

            send(cmd)
            for line in p.stdout:
                packet = json.loads(line)
                if "result" in packet:
                    record["result"] = packet["result"]
                    break
                call = {"begin": now(), "op": packet["request"]}
                record["calls"].append(call)
                response = handle(call, packet["data"])
                call["end"] = now()
                if response == "interrupt":
                    p.kill()
                    record["result"] = {"action": "interrupted"}
                    break
                send(response)
            record["exit"] = p.wait(timeout=8)
        finally:
            if p.poll() is None:
                p.kill()
    record["end"] = now()
    return record


def study(ask, zone, folder, origin):
    channel = folder / "shop.sock"

    def api(op, **opts):
        return ask("firstinbox", op=op, **opts)

    def publish(pair, ttl):
        rec = {
            "begin": now(),
            "row": api("joint", price=pair[0], fee=pair[1], ttl=ttl),
            "saved": now(),
        }
        raw = api("fresh", slot=0)
        raw.pop()
        rec.update(truth=raw, tested=now())
        need(raw[5] == [[pair[0], 0, pair[1], sum(pair), []]])
        origin.hint = rec["hint"] = api("export")
        public.validate(origin.hint)
        need(origin.hint["now"] == rec["row"])
        rec["published"] = now()
        return rec

    def read(first=False, **args):
        t = now()
        raw = api("prime" if first else "return", slot=0, **args)
        done = now()
        body = raw.pop().encode()
        try:
            q = app.extract(body, "trial", "INBOX-0", done, now())
        except ValueError:
            need(done >= raw[6]["now"][-1] * 1000)
            q = None
        return {"start": t, "end": done, "raw": raw, "quote": q}

    store = {
        "versions": ask("versions"),
        "seed": api("seed", prices=[95000]),
        "runs": [],
    }
    store["anchor"] = publish(lab.HIGH, 300)
    for i, (name, hidden, final) in enumerate(cases(zone)):
        print(zone, name, file=sys.stderr, flush=True)
        need(lab.screen({"reset": True}) is True)
        r = {"case": name, "initial": publish(lab.LOW, 300)}
        store["runs"].append(r)
        w = r["watch"] = {
            "shop": "trial",
            "sku": "INBOX-0",
            "enabled": True,
            "limit": 100000,
            "until": now() // 1000 + 150,
        }
        en = r["enroll"] = read(i == 0)
        tickets = {}

        def step(stage, verb="tick", r=r, name=name, tickets=tickets, w=w, en=en):
            rec = r[stage] = {}
            for mode in order(zone):
                if (
                    mode == "event"
                    and verb == "tick"
                    and not (name == "notified" and stage == "return")
                ):
                    continue

                def handle(c, data, mode=mode, stage=stage):
                    if c["op"] == "public":
                        reply, sizes = http.get(channel, **data)
                        c.update(
                            match=data["match"],
                            style=data["style"],
                            status=reply["status"],
                            etag=reply["etag"],
                            sizes=sizes,
                        )
                        return reply
                    if c["op"] == "cart":
                        c["headers"] = data["headers"]
                        if name == "failedRead" and stage == "return":
                            c["unavailable"] = True
                            return None
                        hdr = data["headers"]
                        f = c["cart"] = read(
                            **({"after": hdr[app.HEADER]} if hdr else {})
                        )
                        return f["quote"]
                    if c["op"] == "lookup":
                        need(tickets[mode] == data["ticket"])
                        old = c["found"] = lab.screen({"lookup": data["ticket"]})
                        return old | {"ticket": data["ticket"]} if old else None
                    need(c["op"] == "show" and mode not in tickets)
                    ticket = tickets[mode] = data["ticket"]
                    c["candidate"] = {k: v for k, v in data.items() if k != "ticket"}
                    screen = c["screen"] = lab.screen(
                        {
                            "ticket": ticket,
                            "mode": mode,
                            "seq": data["seq"],
                            "key": "0",
                            "sku": data["sku"],
                            "total": data["total"],
                            "until": data["before_ms"],
                        }
                    )
                    need("shown" in screen)
                    if name == "lostAck" and stage == "return":
                        return "interrupt"
                    return {
                        "ticket": ticket,
                        "seq": data["seq"],
                        "total": data["total"],
                        "shown_ms": screen["shown"],
                    }

                cmd = {"op": verb}
                if verb == "register":
                    cmd.update(cart=en["quote"], mode=mode, watch=w)
                db = folder / (name + "-" + mode + ".db")
                rec[mode] = process(db, cmd, handle)
                if rec[mode]["exit"] != 0:
                    need(
                        (
                            stage == "return"
                            and name in ("failedRead", "lostAck", "expired")
                        )
                        or name == "expired"
                    )

        step("open", "register")
        step("start")
        if name == "withdrawn":
            step("cancel", "cancel")
        r["missed"] = [publish(x, 120) for x in hidden]
        if name == "seenHigh":
            step("above")
        lab.wait((en["end"] // 1000 + 1) * 1000 + 10)
        state = r["final"] = publish(final, 2 if name in ("expired", "later") else 5)
        stop = state["row"][4] * 1000
        if name in ("expired", "later"):
            lab.wait(stop)
            if name == "later":
                r["reset"] = publish(lab.HIGH, 120)
                r["second"] = publish(lab.LOW, 5)
                stop = r["second"]["row"][4] * 1000
        step("return")
        if name in ("failedRead", "lostAck", "quiet", "lastLost"):
            step("retry")
        step("status", "status")
        r["done"] = now()
        if name not in ("expired", "withdrawn"):
            need(r["done"] < stop)
        lab.wait(stop)
        r["closed"] = publish(lab.HIGH, 120)
    store["orders"] = api("end")[0]
    return store


def measure(zone):
    need(socket.if_nameindex() == [(1, "lo")] and Path.cwd() == Path("/lab"))
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        seller.prepare(folder)
        lab.adapt(folder)
        path = folder / "store.php"
        key = "$op=$input['op'];"
        src = path.read_text()
        need(src.count(key) == 1)
        path.write_text(
            src.replace(
                key,
                key
                + "\nif ($op==='export') {require __DIR__.'/public.php';ow_reply(ow_firstwindow_public(get_option('ow_ib_ids')[0]));}\n",
            )
        )
        (folder / "public.php").write_bytes(EXPORT.read_bytes())
        with (
            patch.object(runtime, "HERE", folder),
            runtime.store(zone, bytecode=True) as ask,
            http.serve(folder / "shop.sock") as origin,
        ):
            return study(ask, zone, folder, origin)


if __name__ == "__main__":
    for zone in ("UTC", "Asia/Seoul"):
        lab.emit({"finished": measure(zone)})
