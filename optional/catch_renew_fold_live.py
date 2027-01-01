"""Two seller saves after an actual disconnect. All network and desktops are private."""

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

from tools import offerwatch_renew_fold as fold

from . import catch_renew_correct_live as lab
from .catch_renew_sift_live import LOG, api, flash, ms, saves, tls, wait, web

STORE = "shop.example"
LANES = ("stop", "last", "latest", "all", "changes", "fold")
CASES = ("cancel", "sold", "price", "cut", "standing", "other")
BACK = 3900


def schedule(case, base):
    original = {"id": 10, "sale": 95000, "start": base, "end": base + 6, "stock": 7}
    cancel = {"id": 10, "sale": None}
    other = dict(original, id=11, sale=84000)
    yield base + 0.02, original
    yield (
        base + 1.7,
        {
            "cancel": cancel,
            "sold": dict(original, stock=0),
            "price": dict(original, sale=95001),
            "cut": dict(original, end=base + 5),
            "standing": cancel,
            "other": other,
        }[case],
    )
    yield (
        base + 2.85,
        (
            other
            if case == "standing"
            else {"id": 11, "sale": None}
            if case == "other"
            else original
        ),
    )


def recovery(k, pages):
    a, b, c = pages
    if k == "fold":
        body = fold.publish(STORE, [[1, a], [2, b], [3, c]])
    else:
        body = {
            "store": STORE,
            "base": 2 if k == "last" else 1,
            "head": 3,
            "at": c["at"],
        }
        if k == "all":
            body[k] = [b, c]
        elif k == "latest":
            body[k] = c
        elif k == "changes":
            body[k] = [fold.clear.compact(a, b), fold.clear.compact(b, c)]
        elif k == "last":
            body["cuts"] = fold.clear.compact(b, c)
        else:
            assert k == "stop"
    return lab.encode(3, body)


def recover(k, original, raw, now):
    body = json.loads(raw.split(b"data: ", 1)[1])
    assert lab.encode(3, body) == raw and body["store"] == STORE and body["head"] == 3
    (active,) = original["items"]
    end = active[-1]
    if k == "fold":
        return fold.apply_packet(STORE, 1, 3, active, now, body)
    if k == "stop":
        limit = 0
    elif k == "all":
        return fold.replay(
            active, [[1, original], [2, body[k][0]], [3, body[k][1]]], now
        )
    elif k == "latest":
        return {"until_ms": 0, **fold.clear.check(original, body[k], now)}
    else:
        # 'last' deliberately ignores the wrong base, simulating a lost predecessor.
        lists = body[k] if k == "changes" else [body["cuts"]]
        limit = min(dict(cuts).get(active[0], end) for cuts in lists)
    return fold.decision(end, limit, now)


@contextmanager
def bridge():
    class Stream(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            k = self.path.removeprefix("/watch/")
            assert self.path == "/watch/" + k and k in LANES
            assert (
                self.headers["Host"] == tls.HOST
                and self.headers["Accept"] == "text/event-stream"
            )
            cursor = self.headers.get("Last-Event-ID")
            assert cursor in (None, "1")
            assert sorted(h.lower() for h in self.headers) == [
                "accept",
                "accept-encoding",
                "host",
            ] + (["last-event-id"] if cursor else [])
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            limit = time.monotonic() + 7
            while len(history := saves()) < (3 if cursor else 1):
                assert time.monotonic() < limit
                time.sleep(0.005)
            pages = [p for _, p in history]
            raw = recovery(k, pages) if cursor else lab.frame("full", 1, None, pages[0])
            self.wfile.write(raw)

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


def trial(case, call, site, screens, home, port):
    call(action="terms", ids=[10, 11], sale=None, stock=7)
    LOG.write_bytes(b"")
    logs = {k: {"reads": [], "events": []} for k in screens}
    ctx = ssl.create_default_context(cafile=tls.CERT)

    def snapshot(k, path):
        sent = ms()
        blob = flash.read(site["port"], path)
        page = api.parse(blob, path)
        got = ms()
        api.wire.fresh(sent / 1000, page.at, got / 1000)
        assert not page.more
        logs[k]["reads"].append([sent, got, len(blob), json.loads(blob)])
        return sent, page, got

    def receive(k, cursor=None):
        conn = HTTPSConnection(tls.HOST, timeout=8, context=ctx)
        conn._create_connection = tls.route(port)
        headers = {"Accept": "text/event-stream"}
        if cursor:
            headers["Last-Event-ID"] = cursor
        try:
            sent = ms()
            conn.request("GET", "/watch/" + k, headers=headers)
            response = conn.getresponse()
            assert (
                response.status == 200
                and response.getheader("Content-Type") == "text/event-stream"
            )
            raw = response.read(65536)
            logs[k]["events"].append([sent, ms(), cursor, raw.decode("ascii")])
            return raw
        finally:
            conn.close()

    for k in screens:
        with api.dbops.state(home / k, tls.SITE) as db:
            _, catalog, got = snapshot(k, api.CATALOG)
            api.enroll(
                db,
                [{"id": 10, "sku": "CL-01", "budget": 100000, "hours": 24}],
                catalog,
                got / 1000,
            )
            logs[k]["registered"] = ms()
    base = int(time.time() + 1.55)
    changes = []

    def seller():
        for due, terms in schedule(case, base):
            wait(due)
            sent = ms()
            call(action="terms", **terms)
            changes.append([sent, ms(), terms])

    def worker(k):
        log = logs[k]
        screen = screens[k]
        with api.dbops.state(home / k, tls.SITE) as db:
            raw = receive(k)
            local = {
                w["id"]: (w["sku"], w["cap"])
                for w in api.dbops.pending(db, time.time())
            }
            assert lab.sift.match("json", raw, 1, local)
            cursor = raw.splitlines()[0].decode().removeprefix("id: ")
            start, page, got = snapshot(k, api.BULLETIN)
            ((product, end),) = api.dbops.decide(
                db, start / 1000, (page.at, page.items), got / 1000
            )
            assert not api.dbops.pending(db, time.time())
            original = log["reads"][-1][-1]
            assert original["items"] == saves()[0][1]["items"]
            ticket, duration = lab.show(screen, product, end)
            log["shown"] = [
                ms(),
                ticket,
                duration,
                product.id,
                product.sku,
                product.total,
            ]
            wait(base + BACK / 1000)
            result = recover(k, original, receive(k, cursor), ms())
            log["result"] = [ms(), result]
            if result["decision"] != "keep":
                if result["until_ms"]:
                    wait(result["until_ms"] / 1000 - 0.18)
                begin = ms()
                screen.close(ticket)
                log["closed"] = [begin, ms(), ticket]

    frames = []
    with ThreadPoolExecutor(max_workers=7) as pool:
        jobs = [pool.submit(worker, k) for k in screens] + [pool.submit(seller)]
        wait(base - 0.1)
        while time.time() < base + 6.35:
            before = ms()
            values = "".join(lab.SYMBOL[s.state()] for s in screens.values())
            frames.append([before, ms(), values])
            time.sleep(0.009)
        for job in jobs:
            job.result()
    print(case, [k for k in logs if "closed" in logs[k]], file=sys.stderr, flush=True)
    return {
        "case": case,
        "base": base,
        "changes": changes,
        "saves": saves(),
        "logs": logs,
        "frames": frames,
    }


def main():
    assert tls.private()
    group = sys.argv[1]
    assert group in ("first", "repeat")
    lanes = LANES if group == "first" else LANES[::-1]
    with (
        patch.object(web, "setup", lab.setup),
        web.store() as (call, site, audit),
        bridge() as port,
        ExitStack() as stack,
    ):
        assert site["ids"] == [10, 11]
        screens = {k: stack.enter_context(lab.nd.desktop()) for k in lanes}
        templates = [lab.calibrate(s) for s in screens.values()]
        assert all(t == templates[0] for t in templates)
        rows = []
        for case in CASES if group == "first" else CASES[::-1]:
            with tempfile.TemporaryDirectory() as directory:
                rows.append(trial(case, call, site, screens, Path(directory), port))
        print(
            json.dumps(
                {
                    "templates": templates[0],
                    "pixels": screens[lanes[0]].templates,
                    "versions": call("versions"),
                    "audit": audit,
                    "rows": rows,
                },
                separators=(",", ":"),
            )
        )


if __name__ == "__main__":
    main()
