"""Repeated origin checks and stalled relays on six private Linux displays."""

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
from queue import Empty, Queue
from threading import Thread
from unittest.mock import patch

from docs.downloads import offerwatch_proof as proof

from . import catch_renew_correct_live as lab
from .catch_renew_sift_live import LOG, api, flash, ms, saves, tls, wait, web

PERIOD = 120
TTL = 450
TICKS = tuple(range(1000, 4800, PERIOD))
LANES = (*proof.MODES, "direct")
RAISE = ("replay", "queue", "silent", "live")
CASES = (*RAISE, "stable", "brief", "held", "other")


def schedule(case, base):
    product = {"id": 10, "sale": 95000, "start": base, "end": base + 5, "stock": 7}
    yield base + 0.02, product
    if case in RAISE:
        yield base + 2.18, dict(product, sale=95001)
    elif case == "other":
        yield base + 2.18, dict(product, id=11, sale=84000)


def index(case, k, i):
    t = TICKS[i]
    if k == "poll":
        return None
    if case == "silent" and t >= 2560:
        return None
    if k == "direct":
        return i
    if case == "brief" and t in (2560, 2680):
        return None
    if case in ("replay", "held") and t >= 2560:
        return TICKS.index(2440)
    if case == "queue" and t >= 2200:
        n = i - TICKS.index(2200)
        return TICKS.index(2200) + n // 3 if n % 3 == 0 else None
    return i


def wire(k, pages, stamp):
    head = len(pages)
    if k == "direct":
        body = proof.pack([head, stamp, pages[-1]])
    else:
        cuts = [] if head == 1 else lab.reader.compact(pages[0], pages[1])
        body = proof.encode("html" if k == "html" else "json", head, stamp, cuts)
    return ("data: " + body + "\n\n").encode("ascii")


def process(k, display, active, packet, now):
    assert packet.startswith("data: ") and packet.endswith("\n\n")
    content = packet[6:-2]
    if k == "direct":
        head, stamp, page = json.loads(content)
        if head == 1:
            # The original published page may predate the subsequent live GET.
            assert page["items"] == active["items"]
            rows = []
        else:
            rows = lab.reader.compact(active, page)
        content = proof.encode("json", head, stamp, rows)
    return display.read(now, content)


@contextmanager
def bridge(feeds):
    class Stream(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            k = self.path.removeprefix("/watch/")
            assert self.path == "/watch/" + k and k in feeds
            assert (
                self.headers["Host"] == tls.HOST
                and self.headers["Accept"] == "text/event-stream"
            )
            assert sorted(h.lower() for h in self.headers) == [
                "accept",
                "accept-encoding",
                "host",
            ]
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            stream = feeds[k]
            while msg := stream.get(timeout=9):
                self.wfile.write(msg)
                self.wfile.flush()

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


def trial(case, call, site, screens, home, port, feeds, monitor=None):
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

    inbox = {k: Queue() for k in screens}
    feeds.update({k: Queue() for k in screens})
    checks = []

    def receive(k):
        log = logs[k]
        conn = HTTPSConnection(tls.HOST, timeout=8, context=ctx)
        conn._create_connection = tls.route(port)
        try:
            log["open"] = ms()
            conn.request("GET", "/watch/" + k, headers={"Accept": "text/event-stream"})
            response = conn.getresponse()
            assert (
                response.status == 200
                and response.getheader("Content-Type") == "text/event-stream"
            )
            head = response.readline(128)
            raw = head + response.readline(65536) + response.readline(2)
            log["initial"] = [ms(), raw.decode("ascii")]
            inbox[k].put(raw)
            while line := response.readline(65536):
                raw = line + response.readline(2)
                entry = [ms(), None, raw.decode("ascii")]
                log["events"].append(entry)
                inbox[k].put(entry)
            log["eof"] = ms()
        finally:
            conn.close()

    def publish():
        while not (history := saves()):
            assert ms() < (base + 2) * 1000
            time.sleep(0.004)
        assert len(history) == 1
        for k in screens:
            feeds[k].put(lab.frame("full", 1, None, history[0][1]))
        samples = []
        for i, t in enumerate(TICKS):
            wait(base + t / 1000)
            stamp = ms()
            pages = [page for _, page in saves()]
            checks.append([stamp, ms(), len(pages)])
            samples.append((pages, stamp))
            for k in screens:
                j = index(case, k, i)
                if j is not None:
                    feeds[k].put(wire(k, *samples[j]))
        wait(base + 5.04)
        for k in screens:
            feeds[k].put(None)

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
            raw = inbox[k].get(timeout=6)
            local = {
                w["id"]: (w["sku"], w["cap"])
                for w in api.dbops.pending(db, time.time())
            }
            assert lab.sift.match("json", raw, 1, local)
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
            if monitor is not None:
                return monitor(case, base, k, log, screen, inbox[k], snapshot)
            display = proof.Display(
                "json" if k == "direct" else k, product.id, got, end * 1000, TTL
            )
            while True:
                if ms() >= display.until:
                    break
                try:
                    entry = inbox[k].get(timeout=max(0, display.until - ms()) / 1000)
                except Empty:
                    continue
                now = ms()
                if now >= display.until:
                    break
                entry[1] = now
                process(k, display, original, entry[2], now)
            log["until"] = display.until
            if display.until < (end * 1000 - 180):
                begin = ms()
                screen.close(ticket)
                log["closed"] = [begin, ms(), ticket]

    frames = []
    with ThreadPoolExecutor(max_workers=14) as pool:
        jobs = [pool.submit(f, k) for k in screens for f in (worker, receive)] + [
            pool.submit(seller),
            pool.submit(publish),
        ]
        wait(base - 0.1)
        while time.time() < base + 5.35:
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
        "checks": checks,
    }


def main(methods=LANES, monitor=None):
    assert tls.private()
    group = sys.argv[1]
    assert group in ("first", "repeat")
    feeds = {}
    lanes = methods if group == "first" else methods[::-1]
    with (
        patch.object(web, "setup", lab.setup),
        web.store() as (call, site, audit),
        bridge(feeds) as port,
        ExitStack() as stack,
    ):
        assert site["ids"] == [10, 11]
        screens = {k: stack.enter_context(lab.nd.desktop()) for k in lanes}
        templates = [lab.calibrate(s) for s in screens.values()]
        assert all(t == templates[0] for t in templates)
        rows = []
        for case in CASES if group == "first" else CASES[::-1]:
            with tempfile.TemporaryDirectory() as directory:
                rows.append(
                    trial(
                        case, call, site, screens, Path(directory), port, feeds, monitor
                    )
                )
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
