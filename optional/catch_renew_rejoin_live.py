"""Restart actual agent readers against a disposable Woo store and local SSE bridge."""

import json
import os
import ssl
import subprocess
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

KINDS = ("direct", "tail", "history", "latest", "dated")
COMPARISON = ("paced", "latest", "dated", "seller", "slow")


def lanes(group):
    return COMPARISON if group == "compare" else KINDS


GROUPS = {
    "compare": [
        ("expired", 2),
        ("open", -2),
        ("expired", 0),
        ("revoked", 2),
        ("expired", 3),
        ("expired", 1),
    ],
    "first": [
        ("expired", 0),
        ("open", -2),
        ("revoked", 1),
        ("later", 0),
        ("over", 1),
        ("expired", 1),
    ],
    "repeat": [
        ("over", 0),
        ("expired", 1),
        ("later", 1),
        ("revoked", 0),
        ("open", -2),
        ("expired", 0),
    ],
    "controls": [("past", 0), ("cancel", 0), ("sold", 0), ("withdraw", 0), ("high", 0)],
}


def selections(kind, cursor, head):
    """The bridge uses one observed high-water mark for replay and live delivery."""
    assert 1 <= cursor <= head
    if kind == "tail" or head == cursor:
        return []
    if kind == "history":
        return list(range(cursor + 1, head + 1))
    assert kind in ("latest", "dated", "seller", "slow")
    return [head]


def frame(kind, seq, snapshot, opened=0):
    page = api.parse(json.dumps(snapshot).encode(), api.BULLETIN)
    offers = sift.rows(page)
    if kind == "seller":
        offers = [r for r in offers if page.items[r[0]].end * 1000 > opened]
    if kind not in ("dated", "slow"):
        return sift.event("json", seq, offers)
    for row in offers:
        row.append(page.items[row[0]].end)
    data = json.dumps(offers, separators=(",", ":"))
    return f"id: {seq}\ndata: {data}\n\n".encode("ascii")


def matches(kind, content, seq, local, now):
    if kind == "slow":
        now -= 2000
    if kind not in ("dated", "slow"):
        return sift.match("json", content, seq, local)
    head = f"id: {seq}\ndata: ".encode()
    if not content.startswith(head) or not content.endswith(b"\n\n"):
        raise ValueError("unexpected event")
    items = json.loads(content[len(head) : -2])
    if (
        type(items) is not list
        or len(items) > 300
        or any(type(r) is not list or len(r) != 4 for r in items)
    ):
        raise ValueError("invalid rows")
    valid = []
    for pid, sku, total, end in items:
        if api.wire.integer(end, 1, api.wire.EPOCH) * 1000 > now:
            valid.append([pid, sku, total])
    if head + json.dumps(items, separators=(",", ":")).encode() + b"\n\n" != content:
        raise ValueError("unexpected encoding")
    sift.event("json", seq, [r[:3] for r in items])
    return sift.match("json", sift.event("json", seq, valid), seq, local)


@contextmanager
def service(study):
    class Stream(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            kind = self.path.removeprefix("/stream/")
            assert self.path == "/stream/" + kind and self.headers["Host"] == tls.HOST
            keys = sorted(v.lower() for v in self.headers)
            expected = ["accept", "accept-encoding", "host"]
            cursor = None
            if kind != "init":
                expected.append("last-event-id")
                cursor = int(self.headers["Last-Event-ID"])
            assert keys == expected
            history = saves()
            head = len(history)
            initial = [1] if kind == "init" else study.selections(kind, cursor, head)
            opened = ms()
            self.server.trace.append([opened, kind, cursor, head])
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            for seq in initial:
                self.wfile.write(study.frame(kind, seq, history[seq - 1][1], opened))
            if kind != "init":
                while time.time() < self.server.until:
                    for _, page in saves()[head:]:
                        head += 1
                        self.wfile.write(study.frame(kind, head, page))
                    time.sleep(0.02)

    class Server(ThreadingHTTPServer):
        request_queue_size = 16

    with Server(("127.0.0.1", 0), Stream) as s:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(tls.CERT, tls.KEY)
        s.socket = ctx.wrap_socket(s.socket, server_side=True)
        s.trace = []
        th = Thread(target=s.serve_forever, daemon=True)
        th.start()
        try:
            yield s
        finally:
            s.shutdown()
            th.join()


def agent(study):
    assert tls.private() and os.environ["DBUS_SESSION_BUS_ADDRESS"].startswith(
        "unix:path=/tmp/offer-screen-"
    )
    kind, home, store, port, base, (open_delay, hold) = json.load(sys.stdin)
    log = {"pid": os.getpid(), "boot": ms(), "reads": []}
    with api.dbops.state(Path(home), tls.SITE) as db:

        def read(path):
            start = ms()
            body = flash.read(store, path)
            page = api.parse(body, path)
            got = ms()
            assert not page.more
            api.wire.fresh(start / 1000, page.at, got / 1000)
            log["reads"].append(
                [start, got, len(body), page.at, list(page.items.values())]
            )
            return start, page, got

        def confirm():
            start, page, got = read(api.BULLETIN)
            found = api.dbops.decide(
                db, start / 1000, (page.at, page.items), got / 1000
            )
            log["reads"][-1].append(ms())
            for item, deadline in found:
                assert "notice" not in log
                ok = api.wire.desktop(item, deadline, os.environ.copy())
                log["notice"] = [ms(), item.id, item.sku, item.total, deadline, ok]

        if kind == "init":
            _, page, got = read(api.CATALOG)
            api.enroll(
                db,
                [{"id": 10, "sku": "CL-01", "budget": 100000, "hours": 24}],
                page,
                got / 1000,
            )
            with db:
                db.execute("CREATE TABLE progress(seq INTEGER)")
                db.execute("INSERT INTO progress VALUES(0)")
        (cursor,) = db.execute("SELECT seq FROM progress").fetchone()
        log["cursor"] = cursor
        if kind in ("direct", "paced"):
            if kind == "paced":
                wait(base + 1)
            confirm()
            wait(base + (3 if kind == "paced" else 4))
            confirm()
        else:
            if open_delay:
                wait(base + open_delay / 1000)
            conn = HTTPSConnection(
                tls.HOST,
                timeout=12,
                context=ssl.create_default_context(cafile=tls.CERT),
            )
            conn._create_connection = tls.route(port)
            headers = {"Accept": "text/event-stream"}
            if cursor:
                headers["Last-Event-ID"] = str(cursor)
            log["enter"] = ms()
            conn.request("GET", "/stream/" + kind, headers=headers)
            try:
                resp = conn.getresponse()
                assert (
                    resp.status == 200
                    and resp.getheader("Content-Type") == "text/event-stream"
                )
                log["events"] = []
                while head := resp.readline(128):
                    message = head + resp.readline(65536) + resp.readline(2)
                    seq = int(head.removeprefix(b"id: "))
                    assert seq > cursor
                    if log["events"] or kind in ("init", "history"):
                        assert seq == cursor + 1
                    if (hold or open_delay) and not log["events"]:
                        log["received"] = ms()
                        if hold:
                            wait(base + hold / 1000)
                    now = ms()
                    table = {
                        w["id"]: (w["sku"], w["cap"])
                        for w in api.dbops.pending(db, now / 1000)
                    }
                    hit = study.matches(kind, message, seq, table, now)
                    log["events"].append([now, message.decode(), hit])
                    if hit and "trigger" not in log:
                        assert kind != "init"
                        log["trigger"] = seq
                        confirm()
                    cursor = seq
                    with db:
                        db.execute("UPDATE progress SET seq=?", (seq,))
                log["closed"] = ms()
                if kind != "init" and "trigger" not in log:
                    log["trigger"] = 0
                    confirm()
            finally:
                conn.close()
        log["saved"] = db.execute("SELECT seq FROM progress").fetchone()[0]
        log["pending"] = len(api.dbops.pending(db, time.time()))
    log["exit"] = ms()
    print(json.dumps(log))


def schedule(case, phase, base):
    def sale(start, value=95000, stock=7):
        return {
            "id": 10,
            "sale": value,
            "start": start,
            "end": start + 4,
            "stock": stock,
        }

    if case in ("expired", "past"):
        yield base - 5 + 0.02, sale(base - 5)
    if case in ("revoked", "cancel"):
        yield base - 3 + 0.02, sale(base - 3)
        yield base - 1.9, {"id": 10, "sale": None}
    if case == "over":
        yield base - 2 + 0.02, sale(base - 2, 95001)
    if case == "later":
        yield base - 2 + 0.02, {**sale(base - 2, 84000), "id": 11}
    if case not in ("past", "cancel"):
        t = base + phase
        yield (
            t + (0.02 if phase else 0.22),
            sale(t, 95001 if case == "high" else 95000, 0 if case == "sold" else 7),
        )


def delays(case, kind):
    return 0, 0


def trial(case, phase, call, site, screens, home, server, study):
    call(action="terms", ids=[10, 11], sale=None, stock=7)
    LOG.write_bytes(b"")
    call(action="terms", id=11, stock=6)
    assert len(saves()) == 1
    server.trace.clear()

    def execute(k, base=None):
        args = [
            k if base else "init",
            str(home / k),
            site["port"],
            server.server_port,
            base,
            study.delays(case, k) if base else (0, 0),
        ]
        proc = subprocess.run(
            [sys.executable, "-B", "-m", study.__spec__.name, "agent"],
            input=json.dumps(args),
            cwd="/lab",
            env={**screens[k].env, "PYTHONPATH": "/lab"},
            text=True,
            capture_output=True,
            timeout=22,
            check=False,
        )
        if proc.returncode:
            raise ValueError(proc.stderr[-1200:])
        return json.loads(proc.stdout)

    with ThreadPoolExecutor(max_workers=len(screens) + 1) as pool:
        initial = dict(zip(screens, pool.map(execute, screens), strict=True))
        stopped = ms()
        if case == "withdraw":
            for k in screens:
                with api.dbops.state(home / k, tls.SITE) as db:
                    assert api.dbops.remove(db, 10) == 1
        first = min(when for when, _ in study.schedule(case, phase, 0))
        base = int(time.time() + max(0, -first) + 1.2)
        server.until = base + 6
        changes = []

        def change():
            for when, terms in study.schedule(case, phase, base):
                wait(when)
                before = ms()
                call(action="terms", **terms)
                changes.append([before, ms(), terms])

        seller = pool.submit(change)
        wait(base - 0.13)
        frames = [[ms(), *[s.state() for s in screens.values()]]]
        wait(base)
        jobs = {k: pool.submit(execute, k, base) for k in screens}
        while time.time() < base + max(6.6, phase + 4.25):
            frames.append([ms(), *[s.state() for s in screens.values()]])
            time.sleep(0.036)
        seller.result()
        logs = {k: v.result() for k, v in jobs.items()}
    print(
        case,
        phase,
        [k for k, v in logs.items() if "notice" in v],
        file=sys.stderr,
        flush=True,
    )
    return {
        "case": case,
        "phase": phase,
        "base": base,
        "initial": initial,
        "stopped": stopped,
        "changes": changes,
        "saves": saves(),
        "logs": logs,
        "connections": server.trace.copy(),
        "frames": frames,
    }


def main(study):
    assert tls.private()
    group = sys.argv[1]
    if group == "agent":
        return agent(study)
    with (
        patch.object(web, "setup", setup),
        web.store() as (call, site, audit),
        service(study) as server,
        ExitStack() as stack,
    ):
        assert site["ids"] == [10, 11]
        screens = {k: stack.enter_context(nd.desktop()) for k in study.lanes(group)}
        templates = [calibrate(s) for s in screens.values()]
        assert all(t == templates[0] for t in templates)
        rows = []
        for case, phase in study.GROUPS[group]:
            with tempfile.TemporaryDirectory() as folder:
                rows.append(
                    trial(case, phase, call, site, screens, Path(folder), server, study)
                )
        print(
            json.dumps(
                {
                    "templates": templates[0],
                    "pixels": screens[study.lanes(group)[0]].templates,
                    "versions": call("versions"),
                    "audit": audit,
                    "rows": rows,
                },
                separators=(",", ":"),
            )
        )


if __name__ == "__main__":
    main(sys.modules[__name__])
