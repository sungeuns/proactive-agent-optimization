"""Real Woo save hooks and private MCP processes, one price scope per guest."""

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import socket
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_reprice as link
from tools.offerwatch_renew_reprice_duration import duration

from . import catch_renew_postmark_cases as plan
from . import catch_renew_reprice_live as store
from .catch_renew_floor_live import HERE, lab, nd, runtime, shop, wire
from .catch_renew_reprice_live import MS, NS, need, observation, sleep_until, stamp

agent = plan.a
APP = Path("/lab/cart.pyz")
SKU = plan.KEY[1]


ARMS = plan.ARMS


class Receiver(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        try:
            self.send_response_only(self.observe())
        except Exception:  # noqa: BLE001 - keep HTTP details out of error logs.
            self.server.failed = True
            self.send_response_only(400)
        self.end_headers()

    def observe(self):
        length = int(self.headers["Content-Length"])
        need(0 < length < 100000)
        arm = self.path.removeprefix("/")
        need(arm in ARMS)
        raw = self.rfile.read(length)
        ms = stamp()
        if re.fullmatch(b"webhook_id=[1-9][0-9]*", raw):
            self.server.pings.append(arm)
            return 204
        need(self.headers["X-WC-Webhook-Topic"] == "product.updated")
        need(self.headers["Content-Type"] == "application/json")
        signed = hmac.digest(self.server.keys[arm].encode(), raw, "sha256")
        need(
            hmac.compare_digest(
                self.headers["X-WC-Webhook-Signature"],
                base64.b64encode(signed).decode(),
            )
        )
        b = json.loads(raw)

        need(
            b["sku"] == SKU
            and b["type"] == "simple"
            and b["stock_status"] == "instock"
            and b["status"] == "publish"
        )
        need(("ow_before" in b) == (arm in ("ledger", "both")))
        seq, tick, end, shipping = b["ow_stamp"]
        need(shipping == 4000 and end == tick + plan.SPAN)
        code = 503 if arm in self.server.reject else 204
        p = {
            "arm": arm,
            "received": ms,
            "size": len(raw),
            "http": code,
            "record": [seq, tick, int(b["price"]) + shipping, 1],
            "end": end,
            "prior": b.get("ow_before"),
        }
        self.server.packets.append(p)
        if self.server.lag:
            time.sleep(self.server.lag / 1000)
        return code


def run(ctx, desk, pool, scene, number, rep, server):
    ask = ctx[0]
    server.packets = []

    def save(total, high):
        server.reject = plan.fail(scene, high)
        r = ask("postmark", op="save", total=total)
        need(
            not server.failed and len(r["updates"]) == 1 and r["updates"][0][2] == total
        )
        return r

    def confirm(total):
        entry = observation(ctx, SKU)
        need(entry[2]["bill"]["total"] == total)
        return entry

    def edit(add):
        return ask(
            "shelf",
            op="rp_edit",
            sku=SKU,
            area=plan.KEY[2],
            add=add,
            notify=plan.KEY[2],
            extra=1,
        )

    with ExitStack() as stack:
        home = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        records = []
        readers = []
        day = stamp() // agent.a.DAY
        week = plan.history(scene, day)
        for i in range(10):
            fmt, kind = plan.order(number, i, rep)
            folder = home / str(i)
            folder.mkdir(mode=0o700)
            db = folder / "watch.db"
            public = folder / "seller"
            link.update(public, agent.PENDING)
            link.update(folder / agent.FILE, week)
            watch = (agent.a.WATCH + f"\nDemo,{SKU},63122,100000,5000\n").encode()
            agent.enroll(db, watch, consent=True, minimum=plan.METHODS[kind])
            with agent.db.device(db) as d:
                joined = d["created"]
            readers.append((db, public))
            records.append(
                {"screen": i, "format": fmt, "method": kind, "joined": joined}
            )

        def boot(paths):
            manager = link.listen(APP, *paths)
            host = manager.__enter__()
            stack.push(manager)
            need(host.items() == [])
            return host

        people = list(pool.map(boot, readers))
        ready = NS()

        amount = plan.LOW if scene == "already" else plan.HIGH
        rise = save(amount, True)
        proof = confirm(amount)
        earlier = ask("postmark", op="run") if scene in plan.DRAIN else None
        sleep_until(
            (rise["updates"][0][1] + (100 if scene == "flash" else plan.WAIT)) * MS
        )
        need(all(d.state() == "blank" for d in desk))
        final = save(plan.LOW, False)
        seq, start = final["updates"][0][:2]
        expiry = start + plan.SPAN
        need(day == start // agent.a.DAY)
        meta = {
            "scene": scene,
            "ready": ready,
            "rise": rise,
            "proof": proof,
            "earlier": earlier,
            "final": final,
            "start": start,
            "history": hashlib.sha256(week).hexdigest(),
        }

        def worker():
            sleep_until((start + plan.LAG.get(scene, 0)) * MS)
            return ask("postmark", op="run")

        scheduled = pool.submit(worker)

        def pipeline():
            meta["fresh"] = confirm(plan.LOW)
            meta["edit"] = edit(True) if scene == "fee" else None

            def handle(r):
                i, kind = r["screen"], r["method"]
                host = people[i]
                db, file = readers[i]
                if plan.channel(kind) in ("queue", "ledger"):
                    scheduled.result()
                raw = plan.body(server.packets, seq, r["format"], kind)
                r["source"] = (
                    [len(raw), hashlib.sha256(raw).hexdigest()] if raw else None
                )
                r.update(
                    cart=None,
                    again=None,
                    revoked=None,
                    claim=None,
                    end=None,
                    issued=None,
                    timeout=None,
                    published=None,
                    at=None,
                    woke=False,
                    items=[],
                )

                if raw is None:
                    need(not host.items())
                    return
                link.update(file, raw)
                r["published"] = NS()
                if stamp() >= start + 2550:
                    r["items"] = host.items()
                    r["at"] = NS()
                    return
                r["woke"] = host.wake(max(0, (start + 2550 - stamp()) / 1000))
                r["items"] = host.items()
                r["at"] = NS()
                if not r["woke"] or not r["items"] or stamp() >= start + 2550:
                    return
                if scene == "withdraw":
                    r["revoked"] = agent.revoke(db)
                r["cart"] = observation(ctx, SKU)
                r["again"] = host.items()
                bill = r["cart"][2]["bill"]
                raw_cart = (
                    agent.a.CART
                    + f"\nDemo,{SKU},63122,{seq},{r['cart'][1] // MS},{bill['total']},1\n"
                ).encode()
                r["claim"] = agent.resolve(db, file, raw_cart)
                r["end"] = host.items()
                if r["claim"]["status"] != "claimed":
                    return
                need(not r["end"] and r["again"] == r["items"])
                at = NS()
                if at // MS < start + 2550:
                    timeout = duration(expiry, at // MS)
                    need(timeout)
                    r["timeout"] = timeout
                    hint = desk[i].send(SKU, timeout)
                    r["issued"] = [at, NS(), hint]

            list(pool.map(handle, records))

        job = pool.submit(pipeline)
        frames = []
        for j in range(166):
            sleep_until((start + j * 25) * MS)
            frames.append([[NS(), screen.state()] for screen in desk])
        job.result()
        need(all(d.state() == "blank" for d in desk))
        meta["reset"] = edit(False) if scene == "fee" else None

        meta["drain"] = scheduled.result()
        meta["packets"] = server.packets
        need(not server.failed and not meta["drain"]["pending"])
        print(
            scene,
            len(server.packets),
            "display",
            sum(bool(r["issued"]) for r in records),
            flush=True,
            file=sys.stderr,
        )
        return {**meta, "lanes": records, "frames": frames}


def study(root, mode, probe):
    rep = mode == "repeat"
    with ExitStack() as stack:
        server = stack.enter_context(HTTPServer(("127.0.0.1", 8080), Receiver))
        server.keys = {arm: secrets.token_hex(32) for arm in ARMS}
        server.pings = []
        server.failed = False
        server.reject = ()
        server.lag = 0
        server.packets = []
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        stack.callback(th.join)
        stack.callback(server.shutdown)
        ctx = stack.enter_context(lab.service(root))
        ask, meta, _, _, log = ctx
        ids = ask("shelf", op="rp_create")
        meta["catalog"] = ids
        ctx = (ask, meta | {"ids": ids}, *ctx[2:])
        meta["registration"] = ask("postmark", op="register", keys=server.keys)
        meta["pings"] = server.pings
        need(
            not server.failed
            and not server.packets
            and sorted(server.pings) == sorted(ARMS)
        )
        screens = [stack.enter_context(nd.desktop()) for _ in plan.LANES]
        meta.update(store.capture(screens))
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=16))
        cases = ("merged",) if probe else plan.STEPS
        meta["runs"] = [
            run(ctx, screens, pool, scene, i, rep, server)
            for i, scene in enumerate(cases[::-1] if rep else cases)
        ]
        meta["cost"] = []
        server.reject = ()
        bench = plan.BENCH[:1] if probe else plan.BENCH
        for defer, lag in bench[::-1] if rep else bench:
            server.lag = lag
            server.packets = []
            saved = ask("postmark", op="save", total=plan.LOW, defer=defer)
            drained = ask("postmark", op="run")
            need(
                not server.failed
                and not drained["pending"]
                and len(server.packets) == 4
            )
            meta["cost"].append(
                {
                    "defer": defer,
                    "lag": lag,
                    "save": saved,
                    "run": drained,
                    "packets": server.packets,
                }
            )
        meta["metrics"] = [json.loads(x) for x in log.read_text().splitlines()]
    return meta


def main(mode):
    need(
        socket.if_nameindex() == [(1, "lo")]
        and not Path("/home").exists()
        and HERE == Path("/lab/optional")
    )
    need(mode in ("first", "repeat"))
    os.umask(0o077)
    root = runtime.HERE
    src = (root / "bootstrap.php").read_text()
    tag = "if ($role==='store_return')"
    shelf = lab.SHELF.read_text()
    anchor = "if ($input['op']==='close')"

    def fragment(name):
        return "\n".join(
            (HERE / ("catch_renew_" + k + name + ".php"))
            .read_text()
            .removeprefix("<?php")
            for k in (("reprice",) if name else ("reprice", "intraday"))
        )

    edge = lab.EDGE.read_text()
    guard = "/^OW-[A-H]$/D"
    pos = "if ($path!=='lab-quote')"
    need(
        src.count(tag)
        == shelf.count(anchor)
        == edge.count(guard)
        == edge.count(pos)
        == 1
    )
    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.object(runtime, "HERE", Path(tmp)),
        patch.object(lab, "EDGE", Path(tmp) / "edge.php"),
    ):
        lab.EDGE.write_text(
            edge.replace(guard, "/^RP-(0[1-9]|1[0-2])$/D").replace(
                pos, fragment("_rate") + pos
            )
        )
        for source, dest in [
            ("reprice_events", "events"),
            ("rateshift_hooks", "previous"),
        ]:
            (runtime.HERE / (dest + ".php")).write_bytes(
                (
                    Path("/lab/tools") / ("offerwatch_renew_" + source + ".php")
                ).read_bytes()
            )
        (runtime.HERE / "bootstrap.php").write_text(
            src.replace(
                tag,
                "if ($role==='postmark') require __DIR__.'/postmark.php';\n"
                + shop.HOOK
                + tag,
            )
        )
        (runtime.HERE / "shelf.php").write_text(
            shelf.replace(anchor, fragment("") + anchor)
        )
        (runtime.HERE / "patch.php").write_bytes((root / "patch.php").read_bytes())
        for f in ("hooks.php", "nativequeue.php"):
            (runtime.HERE / f).write_bytes((root / f).read_bytes())
        (runtime.HERE / "postmark.php").write_bytes(
            (HERE / "catch_renew_postmark.php").read_bytes()
        )
        meta = study(root, mode, sys.argv[2:] == ["probe"])
        if sys.argv[2:] == ["probe"]:
            case = meta["runs"][0]
            print(
                meta["registration"],
                case["rise"],
                case["final"],
                case["drain"],
                case["packets"],
                [(v["method"], v["issued"]) for v in case["lanes"]],
                file=sys.stderr,
            )
            return
    print(wire(meta).decode())


if __name__ == "__main__":
    main(sys.argv[1])
