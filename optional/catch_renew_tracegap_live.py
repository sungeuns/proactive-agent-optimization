"""One store proof, public missing-row service and independent guest verification."""

import json
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from tools import offerwatch_renew_resume_batch as batch
from tools import offerwatch_renew_tracegap as gaps

from . import catch_renew_resume_live as base
from . import catch_renew_tracegap_cases as design
from .catch_renew_resume_live import (
    MS,
    NS,
    device,
    feed,
    need,
    plan,
    query,
    samples,
    sleep_until,
    stamp,
)


@contextmanager
def service(archive):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            need(self.path == "/observations" and self.client_address[0] == "127.0.0.1")
            incoming = self.rfile.read(int(self.headers["Content-Length"]))
            begin = NS()
            rows = [archive[k, r] for k, r in json.loads(incoming)]
            raw = feed.u.pack(rows)
            time.sleep(0.04)
            requests.append([begin, NS(), len(incoming), len(raw)])
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *args):
            pass

    with HTTPServer(("127.0.0.1", 0), Handler) as http:
        thread = Thread(target=http.serve_forever, args=(0.025,), daemon=True)
        thread.start()
        try:
            yield http.server_port, requests
        finally:
            http.shutdown()
            thread.join()


def trial(ctx, desks, pool, scene, fmt, method, rep):
    order = list(plan.SKUS[:: -1 if rep else 1])
    faces = dict(zip(plan.FACES, desks, strict=True))
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "local"
        started = base.history[0]
        at = feed.decode(started)["issued"]
        prefs = [
            {"sku": k, "cap": plan.PRICES[k] + 4000, "mode": "continuous"}
            for k in order
        ]
        need(
            device.apply(
                db,
                "join",
                packet=started,
                head=feed.marker(started),
                prefs=prefs,
                consent=True,
                now=at,
            )
            == {"count": 64}
        )
        need(device.apply(db, "revoke", sku="OW-G", now=at + 1) == {"revoked": True})
        page = ctx[0]("shelf", op="clock", **base.design.settings(6, 2))
        start = page["base"] * 1000
        until = start + 2000
        pub = query(ctx, "full", list(plan.SKUS))[0]
        curr = pub["result"]
        records = [feed.decode(raw)["items"] for raw in base.history[:5]] + [
            curr["rows"]
        ]
        journal, archive = design.mask(scene, records)
        prices = {
            k: plan.feed.document(rec, fmt, True) for k, rec in page["catalog"].items()
        }
        body = {"prices": prices, "until": until}
        if method != "now":
            body["journal"] = gaps.render(journal).decode()
        if method in design.SAFE:
            body.update(
                current=feed.u.render(("demo", "04524", 6, curr["rows"])).decode(),
                issued=curr["at"],
            )
        wire = feed.u.pack(body)
        with service(archive) as (port, requests):
            need(stamp() < start and all(d.state() == "blank" for d in desks))
            job = pool.submit(samples, desks, start)
            sleep_until(start * MS)
            since = NS()
            response = subprocess.check_output(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "optional.catch_renew_tracegap_reader",
                    str(db),
                    str(port),
                    fmt,
                    method,
                ],
                input=wire,
                timeout=10,
            )
            status, lookups, packet, opened = json.loads(response)
            ready = NS()
            need("OW-G" not in status and len(requests) == len(lookups))
            q, values = query(ctx, "full", order)
            selected = [k for k in order if status.get(k) == "yes"]
            before = NS()
            if packet and selected:
                quote = feed.u.render(("demo", "04524", 6, q["result"]["rows"]))
                raw = packet.encode()
                result = batch.accept(db, raw, feed.marker(raw), quote, selected)
                need([v["sku"] for v in result["accepted"]] == selected)
            for k in selected:
                need(values[k] == plan.PRICES[k] + 4000)
            after = NS()
            issued = {}
            for k in selected:
                if k in faces and stamp() < until - 1000:
                    opened_at = NS()
                    tag = faces[k].send(k, 760)
                    issued[k] = [opened_at, NS(), tag]
            finish = NS()
            frames = job.result()
            need(all(s.state() == "blank" for s in desks))
        print(
            scene,
            fmt,
            method,
            len(selected),
            len(requests),
            list(issued),
            file=sys.stderr,
            flush=True,
        )
        return {
            "scene": scene,
            "format": fmt,
            "method": method,
            "sale": page,
            "public": pub,
            "input": len(wire),
            "since": since,
            "lookups": lookups,
            "service": requests,
            "opened": opened,
            "ready": ready,
            "status": status,
            "quote": q,
            "approval": [before, after],
            "issued": issued,
            "finish": finish,
            "frames": frames,
        }


if __name__ == "__main__":
    with (
        patch.object(base, "trial", trial),
        patch.object(base.design, "matrix", design.matrix),
    ):
        base.main(sys.argv[1])
