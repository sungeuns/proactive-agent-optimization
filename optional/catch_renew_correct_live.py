"""A Woo save, a shared public stream and six independent private Linux screens."""

import json
import ssl
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from hashlib import sha256
from http.client import HTTPSConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from docs.downloads import offerwatch_clear as reader
from tools import offerwatch_renew_sift as sift

from .catch_renew_sift_live import (
    LOG,
    api,
    calibrate,
    flash,
    ms,
    nd,
    saves,
    setup,
    tls,
    wait,
    web,
)

LANES = ("fixed", "any", "sku", "total", "full", "delta")
RETRY = ("delta", "lost", "tick80", "full80", "retry80", "retry500")
RESEND = {
    "lost": "fixed",
    "tick80": "any",
    "full80": "full",
    "retry80": "delta",
    "retry500": "delta",
}
DELAY = {"tick80": 80, "full80": 80, "retry80": 80, "retry500": 500}
STAMP = Path("/tmp/save-clock")
CASES = ("reprice", "cancel", "sold", "cut", "other", "same")
GROUPS = {"first": CASES, "repeat": CASES[::-1]}
SYMBOL = {"blank": ".", "exact": "A", "unknown": "?", "lower": "L", "wrong": "W"}


def schedule(group, case, base):
    original = {"id": 10, "sale": 95000, "start": base, "end": base + 5, "stock": 7}
    yield base + 0.02, original
    update = {
        "reprice": dict(original, sale=95001),
        "cancel": {"id": 10, "sale": None},
        "sold": dict(original, stock=0),
        "cut": dict(original, end=base + 4),
        "other": dict(original, id=11, sale=84000),
        "same": dict(original, stock=6),
    }[case]
    yield base + (1.9 if group == "first" else 2.2), update


def encode(seq, body):
    text = json.dumps(body, separators=(",", ":"))
    return f"id: {seq}\ndata: {text}\n\n".encode()


def frame(kind, seq, old, page):
    kind = RESEND.get(kind, kind)
    view = api.parse(json.dumps(page).encode(), api.BULLETIN)
    if seq == 1:
        return sift.event("json", seq, sift.rows(view))
    if kind == "fixed":
        return b""
    if kind == "any":
        return encode(seq, 1)
    if kind in ("sku", "total"):
        return sift.event("id" if kind == "sku" else "json", seq, sift.rows(view))
    if kind == "full":
        return encode(seq, page)
    if kind != "delta":
        raise ValueError("unknown method")
    return encode(seq, reader.compact(old, page))


def action(kind, active, content, now):
    """Return an absolute earlier end, zero for a withdrawal or None for no change."""
    kind = RESEND.get(kind, kind)
    pid, sku, _, live, fee, _, _, _, end = active["items"][0]
    head = b"id: 2\ndata: "
    reader.require(content.startswith(head) and content.endswith(b"\n\n"))
    body = json.loads(content[len(head) : -2])
    reader.require(encode(2, body) == content)
    if kind == "any":
        reader.require(body == 1)
        return 0
    if kind == "sku":
        return None if pid in body else 0
    if kind == "total":
        return None if [pid, sku, live + fee] in body else 0
    if kind == "full":
        result = reader.classify(active, body, now)
        if result == "shorten":
            return next(item[8] for item in body["items"] if item[0] == pid)
        return 0 if result == "close" else None
    reader.require(kind == "delta" and type(body) is list and len(body) <= 1000)
    last, target = 0, None
    for row in body:
        reader.require(type(row) is list and len(row) == 2)
        key, until = row
        last = reader.number(key, last + 1, 2147483647)
        reader.number(until, 0, reader.MAX_TIME)
        if key == pid:
            reader.require(until < end)
            target = until if now < until * 1000 else 0
    return target


def timed_setup(dest):
    setup(dest)
    php = dest / "store.php"
    source = php.read_text()
    anchor = (
        "if (array_key_exists('end', $input)) $p->set_date_on_sale_to($input['end']);"
    )
    need = "wl_require($p->save());"
    assert source.count(anchor) == 1 and source.split(anchor, 1)[1].lstrip().startswith(
        need
    )
    php.write_text(
        source.replace(
            anchor,
            anchor
            + "\n        file_put_contents('/tmp/save-clock', (string)intval(microtime(true)*1000));",
        )
    )


@contextmanager
def channel(kinds):
    class Stream(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            kind = self.path.removeprefix("/watch/")
            assert self.path == "/watch/" + kind and kind in kinds
            assert self.headers["Host"] == tls.HOST
            assert sorted(k.lower() for k in self.headers) == [
                "accept",
                "accept-encoding",
                "host",
            ]
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            previous = None
            for seq in (1, 2):
                until = time.monotonic() + 8
                while len(history := saves()) < seq:
                    assert time.monotonic() < until
                    time.sleep(0.006)
                current = history[seq - 1][1]
                body = frame(kind, seq, previous, current)
                if seq == 2 and kind in DELAY:
                    # Suppress the original at the bridge, deliver only the repeat.
                    wait((history[1][0][0] + DELAY[kind]) / 1000)
                if body:
                    self.wfile.write(body)
                previous = current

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


def show(screen, item, end):
    import dbus

    duration = min(6000, end * 1000 - ms() - 180)
    assert duration >= 350
    # The isolated screen proxy is bound to its verified Dunst owner's unique name.
    ticket = screen.notify.Notify(
        "OfferWatch",
        dbus.UInt32(0),
        "",
        "OfferWatch   /   " + item.sku,
        f"공개가 + 배송비  ·  {item.total:,}원",
        dbus.Array([], signature="s"),
        dbus.Dictionary({"transient": dbus.Boolean(True)}, signature="sv"),
        dbus.Int32(duration),
        timeout=2,
    )
    assert int(ticket) > 0
    return int(ticket), duration


def trial(group, case, call, site, screens, home, port):
    call(action="terms", ids=[10, 11], sale=None, stock=7)
    LOG.write_bytes(b"")
    logs = {k: {"reads": [], "events": []} for k in screens}

    def snapshot(k, path):
        sent = ms()
        blob = flash.read(site["port"], path)
        page = api.parse(blob, path)
        got = ms()
        api.wire.fresh(sent / 1000, page.at, got / 1000)
        assert not page.more
        logs[k]["reads"].append([sent, got, len(blob), json.loads(blob)])
        return sent, page, got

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
    save_calls = []

    def seller():
        for due, terms in schedule(group, case, base):
            wait(due)
            sent = ms()
            call(action="terms", **terms)
            changes.append([sent, ms(), terms])
            if group == "retry":
                save_calls.append(int(STAMP.read_text()))

    def worker(k):
        log = logs[k]
        screen = screens[k]
        conn = HTTPSConnection(
            tls.HOST, timeout=8, context=ssl.create_default_context(cafile=tls.CERT)
        )
        conn._create_connection = tls.route(port)
        with api.dbops.state(home / k, tls.SITE) as db:
            log["open"] = ms()
            conn.request("GET", "/watch/" + k, headers={"Accept": "text/event-stream"})
            try:
                response = conn.getresponse()
                assert (
                    response.status == 200
                    and response.getheader("Content-Type") == "text/event-stream"
                )
                while head := response.readline(128):
                    packet = head + response.readline(65536) + response.readline(2)
                    now = ms()
                    log["events"].append([now, packet.decode("ascii")])
                    if len(log["events"]) == 1:
                        local = {
                            w["id"]: (w["sku"], w["cap"])
                            for w in api.dbops.pending(db, now / 1000)
                        }
                        assert sift.match("json", packet, 1, local)
                        start, page, got = snapshot(k, api.BULLETIN)
                        ((product, end),) = api.dbops.decide(
                            db, start / 1000, (page.at, page.items), got / 1000
                        )
                        assert not api.dbops.pending(db, time.time())
                        active = log["reads"][-1][-1]
                        ticket, duration = show(screen, product, end)
                        log["shown"] = [
                            ms(),
                            ticket,
                            duration,
                            product.id,
                            product.sku,
                            product.total,
                        ]
                    else:
                        assert len(log["events"]) == 2
                        target = action(k, active, packet, now)
                        log["plan"] = [ms(), target]
                        if target is not None:
                            if target:
                                wait(target - 0.18)
                            begin = ms()
                            screen.close(ticket)
                            log["closed"] = [begin, ms(), ticket]
                log["eof"] = ms()
            finally:
                conn.close()

    frames = []
    with ThreadPoolExecutor(max_workers=len(screens) + 1) as pool:
        jobs = [pool.submit(worker, k) for k in screens] + [pool.submit(seller)]
        wait(base - 0.1)
        while time.time() < base + 5.35:
            before = ms()
            values = "".join(SYMBOL[s.state()] for s in screens.values())
            frames.append([before, ms(), values])
            time.sleep(0.009)
        for job in jobs:
            job.result()
    print(case, [k for k in logs if "closed" in logs[k]], file=sys.stderr, flush=True)
    return {
        "case": case,
        "base": base,
        "changes": changes,
        **({"save_calls": save_calls} if save_calls else {}),
        "saves": saves(),
        "logs": logs,
        "frames": frames,
    }


def main():
    assert tls.private()
    group = sys.argv[1]
    kinds = RETRY if group == "retry" else LANES if group == "first" else LANES[::-1]
    with (
        patch.object(web, "setup", timed_setup if group == "retry" else setup),
        web.store() as (call, site, audit),
        channel(kinds) as port,
        ExitStack() as stack,
    ):
        assert site["ids"] == [10, 11]
        screens = {k: stack.enter_context(nd.desktop()) for k in kinds}
        templates = [calibrate(s) for s in screens.values()]
        assert all(t == templates[0] for t in templates)
        rows = []
        for case in CASES if group == "retry" else GROUPS[group]:
            with tempfile.TemporaryDirectory() as directory:
                rows.append(
                    trial(group, case, call, site, screens, Path(directory), port)
                )
        print(
            json.dumps(
                {
                    "templates": templates[0],
                    "pixels": screens[kinds[0]].templates,
                    "versions": call("versions"),
                    "audit": audit,
                    "rows": rows,
                    "reader": sha256(Path(reader.__file__).read_bytes()).hexdigest(),
                },
                separators=(",", ":"),
            )
        )


if __name__ == "__main__":
    main()
