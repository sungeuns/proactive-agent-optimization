"""Disposable two-product WooCommerce lab. Public SSE triggers, independent rechecks."""

import json
import ssl
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from http.client import HTTPSConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from tools import offerwatch_renew_sift as hints

from . import catch_renew_flash_live as flash
from .catch_renew_flash_live import api, calibrate, ms, nd, tls, wait, web

LOG = Path("/tmp/sift.log")
LANES = ("fixed", "any", "id", "html", "json")
GROUPS = {
    "first": [
        ("both", 5),
        ("clean", 3),
        ("other", 4),
        ("over", 5),
        ("restock", 4),
        ("repeat", 3),
    ],
    "again": [
        ("restock", 3),
        ("repeat", 5),
        ("over", 4),
        ("other", 3),
        ("clean", 5),
        ("both", 4),
    ],
    "silent": [
        (name, 4) for name in ("other_only", "over_only", "sold", "withdraw", "cancel")
    ],
}


def setup(dest):
    flash.setup(dest)
    mu = dest / "wordpress/wp-content/mu-plugins"
    seller = mu / "seller.php"
    trigger = "define('OFFERWATCH_BULLETIN_IDS',[10]);"
    code = seller.read_text()
    assert code.count(trigger) == 1
    seller.write_text(code.replace(trigger, trigger.replace("[10]", "[10,11]")))
    (mu / "zsift.php").write_bytes(Path("optional/catch_renew_sift.php").read_bytes())


def saves():
    data = LOG.read_bytes().split(b"\n")
    return [json.loads(line) for line in data[:-1]]


@contextmanager
def channel(until):
    class Stream(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            kind = self.path.removeprefix("/events/")
            assert self.path == "/events/" + kind and kind in LANES[1:]
            assert self.headers["Host"] == tls.HOST
            assert sorted(k.lower() for k in self.headers) == [
                "accept",
                "accept-encoding",
                "host",
            ]
            self.send_response(200)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            sent = 0
            while time.time() < until:
                for _, data in saves()[sent:]:
                    page = api.parse(json.dumps(data).encode(), api.BULLETIN)
                    sent += 1
                    self.wfile.write(hints.event(kind, sent, hints.rows(page)))
                time.sleep(0.02)

    with ThreadingHTTPServer(("127.0.0.1", 0), Stream) as server:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(tls.CERT, tls.KEY)
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()


def stream(port, kind, log, db, recheck):
    conn = HTTPSConnection(
        tls.HOST, timeout=14, context=ssl.create_default_context(cafile=tls.CERT)
    )
    conn._create_connection = tls.route(port)
    start = ms()
    conn.request("GET", "/events/" + kind, headers={"Accept": "text/event-stream"})
    try:
        res = conn.getresponse()
        assert (
            res.status == 200 and res.getheader("Content-Type") == "text/event-stream"
        )
        log["open"] = [start, ms()]
        log["events"] = []
        while head := res.readline(128):
            data = head + res.readline(65536) + res.readline(2)
            seq = len(log["events"]) + 1
            choices = {
                i: (sku, cap)
                for i, sku, cap in db.execute(
                    "SELECT id,sku,cap FROM watch WHERE until > ?", (time.time(),)
                )
            }
            hit = hints.match(kind, data, seq, choices)
            log["events"].append([ms(), data.decode("ascii"), hit])
            if hit and "trigger" not in log:
                log["trigger"] = seq
                recheck()
        log["close"] = ms()
        if "trigger" not in log:
            log["trigger"] = 0
            recheck()
    finally:
        conn.close()


def schedule(case, base, phase):
    start = base + phase

    def sale(pid, value, t, end, stock=7):
        return {"id": pid, "sale": value, "start": t, "end": end, "stock": stock}

    if case in ("other", "both", "repeat", "other_only"):
        yield base + 0.01, sale(11, 84000, base, base + 15)
    if case in ("over", "both", "over_only"):
        yield base + 1.1, sale(10, 95001, base + 1, base + 15)
    if case == "repeat":
        yield base + 1.1, {"id": 11, "stock": 6}
    if case == "restock":
        yield base + 0.01, sale(10, 95000, base, base + 15, 0)
    if case not in ("other_only", "over_only"):
        yield (
            start + 0.01,
            sale(10, 95000, start, start + 3, 0 if case == "sold" else 7),
        )
    if case == "cancel":
        yield start + 0.45, {"id": 10, "sale": None}


def run(call, site, screens, case, phase, home):
    call(action="terms", ids=[10, 11], sale=None, stock=7)
    LOG.write_bytes(b"")
    logs = {k: {"reads": []} for k in LANES}

    def snapshot(k, path):
        sent = ms()
        blob = flash.read(site["port"], path)
        page = api.parse(blob, path)
        now = ms()
        api.wire.fresh(sent / 1000, page.at, now / 1000)
        assert not page.more
        logs[k]["reads"].append(
            [sent, now, len(blob), page.at, list(page.items.values())]
        )
        return sent / 1000, page, now / 1000

    for k, log in logs.items():
        with api.dbops.state(home / k, tls.SITE) as db:
            _, page, now = snapshot(k, api.CATALOG)
            assert list(page.items) == [10, 11]
            api.enroll(
                db,
                [{"id": 10, "sku": "CL-01", "budget": 100000, "hours": 24}],
                page,
                now,
            )
            log["enrolled"] = ms()
            if case == "withdraw":
                assert api.dbops.remove(db, 10) == 1
                log["removed"] = ms()
    base = int(time.time() + 1.5)
    changes = []

    def mutate():
        for due, terms in schedule(case, base, phase):
            wait(due)
            when = ms()
            call(action="terms", **terms)
            changes.append([when, ms(), terms])

    def worker(k):
        log = logs[k]
        with api.dbops.state(home / k, tls.SITE) as db:

            def check():
                if case == "cancel" and k != "fixed":
                    time.sleep(0.9)
                sent, page, now = snapshot(k, api.BULLETIN)
                found = api.dbops.decide(db, sent, (page.at, page.items), now)
                log["reads"][-1].append(ms())
                for item, deadline in found:
                    assert "submit" not in log
                    ok = api.wire.desktop(item, deadline, screens[k].env)
                    log["submit"] = [ms(), item.id, item.sku, item.total, deadline, ok]

            if k == "fixed":
                for t in [2, 6]:
                    wait(base + t)
                    check()
            else:
                stream(port, k, log, db, check)

    frames = []
    with channel(base + 7) as port, ThreadPoolExecutor(max_workers=6) as pool:
        jobs = [pool.submit(worker, k) for k in LANES] + [pool.submit(mutate)]
        while time.time() < base + 8.4:
            frames.append([ms(), *[s.state() for s in screens.values()]])
            time.sleep(0.036)
        for job in jobs:
            job.result()
    print(
        case,
        phase,
        [k for k in LANES if "submit" in logs[k]],
        file=sys.stderr,
        flush=True,
    )
    return {
        "case": case,
        "phase": phase,
        "base": base,
        "changes": changes,
        "saves": saves(),
        "logs": logs,
        "frames": frames,
    }


def main():
    assert tls.private()
    group = sys.argv[1]
    with (
        patch.object(web, "setup", setup),
        web.store() as (call, site, audit),
        ExitStack() as stack,
    ):
        assert site["ids"] == [10, 11]
        screens = {k: stack.enter_context(nd.desktop()) for k in LANES}
        templates = [calibrate(s) for s in screens.values()]
        assert all(t == templates[0] for t in templates)
        rows = []
        for case, phase in GROUPS[group]:
            with tempfile.TemporaryDirectory() as directory:
                rows.append(run(call, site, screens, case, phase, Path(directory)))
        print(
            json.dumps(
                {
                    "templates": templates[0],
                    "pixels": screens["fixed"].templates,
                    "versions": call("versions"),
                    "rows": rows,
                    "audit": audit,
                },
                separators=(",", ":"),
            )
        )


if __name__ == "__main__":
    main()
