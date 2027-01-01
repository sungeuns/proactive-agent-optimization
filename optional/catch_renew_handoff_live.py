"""Confirm storage, recover missed deliveries and measure virtual displays in a local-only shop."""

import base64
import hashlib
import hmac
import json
import re
import secrets
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from queue import Queue
from unittest.mock import patch

from tools import offerwatch_renew_handoff_relay as relay
from tools import offerwatch_renew_reprice as link
from tools.offerwatch_renew_reprice_duration import duration

from . import catch_renew_handoff_cases as plan
from . import catch_renew_postmark_live as base
from . import catch_renew_reprice_live as store
from .catch_renew_floor_live import HERE, lab, nd, runtime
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
            self.ack = None
            self.send_response_only(self.observe())
            if self.ack:
                self.send_header("X-OW-Stored", self.ack)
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
        need("ow_before" in b)
        seq, tick, end, shipping = b["ow_stamp"]
        until = b.get("date_on_sale_to_gmt")
        deadline = (
            int(datetime.fromisoformat(until).replace(tzinfo=timezone.utc).timestamp())
            * 1000
            if until
            else 0
        )
        need(shipping == 4000 and end == (deadline if deadline > tick else tick + 4000))

        problem = plan.behavior(self.server.scene, arm)
        code = 503 if problem == "reject" else 204
        p = {
            "arm": arm,
            "received": ms,
            "size": len(raw),
            "http": code,
            "record": [seq, tick, int(b["price"]) + shipping, 1],
            "end": end,
            "prior": b.get("ow_before"),
            "sale_to": deadline,
        }

        saved = None
        if problem not in ("reject", "no_record", "stale", "false_ack"):
            need(relay.append(self.server.db, p))
            saved = NS()
        ack = ""
        if problem == "stale":
            ack = f"{SKU}.{seq - 1}"
        elif problem == "false_ack" or saved and problem != "missing_header":
            ack = f"{SKU}.{seq}"
        self.server.packets.append(
            {
                "data": p,
                "commit": saved,
                "ack": ack,
                "forward": bool(saved and problem != "silent"),
            }
        )
        if ack:
            self.ack = ack
        return code


class Mail(list):
    def __init__(self):
        super().__init__()
        self.readers = []

    def append(self, row):
        super().append(row)
        if row["forward"]:
            for q in self.readers:
                q.put(("live", row["data"]))


def run(ctx, desk, pool, scene, number, rep, server):
    ask = ctx[0]
    mail = Mail()
    server.packets = mail

    def save(total, high):
        server.scene = "normal" if high else scene
        r = ask("postmark", op="save", total=total, sale=not high)
        need(
            not server.failed
            and len(r["updates"]) == 1
            and r["updates"][0][2] == total
            and len(r["pending"]) == 2
            and not r["responses"]
        )
        return r

    def jobs(arms, check=False):
        return ask("postmark", op="run", arms=arms, check=check)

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
        server.db = home / "relay.db"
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
            agent.enroll(db, watch, consent=True, minimum=plan.D)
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

        sources = [plan.Reader(r["method"], r["format"]) for r in records]

        def publish(i, p, stage):
            r = records[i]
            t = NS()
            outcome = sources[i].consume(p, t // MS)
            if outcome is None:
                return
            state, raw = outcome
            r.setdefault("decisions", []).append(
                [p["arm"], p["record"][0], t, state, stage]
            )
            if not raw:
                return
            db, file = readers[i]
            host = people[i]
            link.update(file, raw)
            if stage == "before":
                need(not host.items())
                r["primed"] = [hashlib.sha256(raw).hexdigest(), NS()]
                return
            need(r["source"] is None)
            r["source"] = [len(raw), hashlib.sha256(raw).hexdigest()]
            r["published"] = NS()
            seq = p["record"][0]
            expiry = p["end"]
            limit = expiry - 1450
            if stamp() < limit:
                r["woke"] = host.wake(max(0, (limit - stamp()) / 1000))
            r["items"] = host.items()
            r["at"] = NS()
            if not r["woke"] or not r["items"] or stamp() >= limit:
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
            if at // MS < limit:
                timeout = duration(expiry, at // MS)
                need(timeout)
                r["timeout"] = timeout
                hint = desk[i].send(SKU, timeout)
                r["issued"] = [at, NS(), hint]
            r["replay"] = agent.resolve(db, file, raw_cart)
            need(not r["replay"]["items"])

        earlier = None if scene in plan.COALESCED else jobs(ARMS)
        for i, r in enumerate(records):
            r.update(
                decisions=[],
                primed=None,
                cart=None,
                again=None,
                revoked=None,
                claim=None,
                end=None,
                issued=None,
                replay=None,
                timeout=None,
                published=None,
                at=None,
                woke=False,
                items=[],
                source=None,
            )
            for p in mail:
                if p["forward"]:
                    publish(i, p["data"], "before")
            mail.readers.append(Queue())
        sleep_until(
            (rise["updates"][0][1] + (100 if scene == "flash" else plan.WAIT)) * MS
        )
        need(all(d.state() == "blank" for d in desk))
        final = save(plan.LOW, False)
        start = final["updates"][0][1]
        expiry = final["schedule"][0][1]
        need(3800 <= expiry - start <= 5000 and day == start // agent.a.DAY)
        meta = {
            "scene": scene,
            "ready": ready,
            "rise": rise,
            "proof": proof,
            "earlier": earlier,
            "final": final,
            "start": start,
            "expiry": expiry,
            "history": hashlib.sha256(week).hexdigest(),
        }

        def worker():
            stages = []

            def scan():
                sleep_until((start + plan.SCAN) * MS)
                at = NS()
                found = json.loads(
                    subprocess.check_output(
                        [
                            sys.executable,
                            "-B",
                            "-S",
                            "-m",
                            "optional.catch_renew_handoff_scan",
                            str(server.db),
                        ],
                        timeout=5,
                    )
                )
                meta["scan"] = [at, NS(), found]
                for i, r in enumerate(records):
                    p = found.get(r["method"])
                    if p is not None:
                        mail.readers[i].put(("scan", p))

            try:
                for check, target in plan.schedule(scene, start, expiry):
                    if target > start + plan.SCAN and "scan" not in meta:
                        scan()
                    sleep_until(target * MS)
                    stages.append(
                        jobs(
                            ("ledger", "direct", "both") if check else ("queue",), check
                        )
                    )
                if "scan" not in meta:
                    scan()
            finally:
                for q in mail.readers:
                    q.put(None)
            return stages

        def handle(i):
            q = mail.readers[i]
            while True:
                p = q.get(timeout=12)
                if p is None:
                    break
                publish(i, p[1], p[0])
            if records[i]["source"] is None:
                need(not people[i].items())

        def pipeline():
            meta["fresh"] = confirm(plan.LOW)
            meta["edit"] = edit(True) if scene == "fee" else None
            list(pool.map(handle, range(len(records))))

        scheduled = pool.submit(worker)
        pipeline_job = pool.submit(pipeline)
        frames = []
        for j in range((expiry - start + 24) // 25 + 6):
            sleep_until((start + j * 25) * MS)
            frames.append([[NS(), d.state()] for d in desk])
        meta["drain"] = scheduled.result()
        pipeline_job.result()
        need(not server.failed and not meta["drain"][-1]["pending"])
        need(all(d.state() == "blank" for d in desk))
        server.scene = "normal"
        server.packets = []
        meta["reset"] = edit(False) if scene == "fee" else None
        meta["expired"] = ask("postmark", op="expire")
        meta["at_end"] = observation(ctx, SKU)
        sleep_until((expiry + 1050) * MS)
        meta["restored"] = observation(ctx, SKU)
        need(meta["restored"][2]["bill"]["total"] == plan.HIGH)
        if "probe" in sys.argv:
            print(
                "expire",
                meta["expired"],
                meta["at_end"][2]["bill"],
                meta["restored"][2]["bill"],
                file=sys.stderr,
            )
        meta["cleanup"] = jobs(ARMS) if meta["expired"]["pending"] else None
        meta["tail"] = server.packets
        need(
            not server.failed
            and len(meta["tail"]) == 2
            and not meta["cleanup"]["pending"]
        )
        print(
            scene,
            expiry - start,
            "ms",
            len(mail),
            "POST",
            sum(bool(r["issued"]) for r in records),
            "shown requests",
            flush=True,
            file=sys.stderr,
        )
        return {**meta, "packets": list(mail), "lanes": records, "frames": frames}


def setup():
    root = runtime.HERE
    src = (HERE / "catch_renew_backstop.php").read_text()
    block = (HERE / "catch_renew_handoff.php").read_text().removeprefix("<?php")
    tag = "if ($op==='expire') {"
    end = "$r['registration'][$arm]="
    need(src.count(tag) == 1 and src.count(end) == 1)
    marker = "if (in_array($arm,['ledger','both'],true)) $body['ow_before']=$prior;"
    need(src.count(marker) == 1)
    src = src.replace(marker, "$body['ow_before']=$prior;")
    src = src.replace(tag, block + "\n" + tag)
    src = src.replace(
        end,
        "$bs=get_option('bs_receivers',[]); $bs[$arm]=$hook->get_id(); update_option('bs_receivers',$bs);\n"
        + end,
    )
    (root / "postmark.php").write_text(src)
    (root / "receipt.php").write_bytes(
        Path("/lab/tools/offerwatch_renew_backstop_receipt.php").read_bytes()
    )


def study(root, mode, probe):
    setup()
    rep = mode == "repeat"
    with ExitStack() as stack:
        server = stack.enter_context(HTTPServer(("127.0.0.1", 8080), Receiver))
        server.keys = {arm: secrets.token_hex(32) for arm in ARMS}
        server.pings = []
        server.failed = False
        server.scene = "normal"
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
        cases = ("after_commit", "no_start", "stale") if probe else plan.STEPS
        meta["runs"] = [
            run(ctx, screens, pool, scene, i, rep, server)
            for i, scene in enumerate(cases[::-1] if rep else cases)
        ]

        meta["metrics"] = [json.loads(x) for x in log.read_text().splitlines()]
        if probe:
            c = meta["runs"][0]
            print(c["expired"], c["tail"], c["lanes"][-1], file=sys.stderr)
    return meta


if __name__ == "__main__":
    with patch.object(base, "study", study):
        base.main(sys.argv[1])
