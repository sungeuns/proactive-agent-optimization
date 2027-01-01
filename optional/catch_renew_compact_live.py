"""Paired WooCommerce, HTTPS, SSE and Linux desktop trials inside an isolated netns."""

import io
import json
import os
import ssl
import subprocess
import sys
import threading
import time
import zlib
from contextlib import ExitStack, contextmanager
from unittest.mock import patch

from tools import offerwatch_renew_bulletin as api
from tools import offerwatch_renew_compact as app
from tools import offerwatch_renew_compact_server as compact
from tools import offerwatch_renew_switchboard as sb
from tools import offerwatch_renew_switchboard_server as hub

from . import catch_renew_bulletin_tls as tls
from . import native_display as nd
from .catch_renew_switchboard_seller_lab import shop
from .catch_renew_watchlist_live import calibrate, wait

LANES = ("html", "whole", "delta", "html_gz", "whole_gz", "delta_gz")
RATES = {"local": 0, "wide": 8192, "medium": 2048, "narrow": 512}
GROUPS = {
    "--main": list(RATES),
    "--mirror": list(reversed(RATES)),
    "--edges": ["gap", "disconnect", "ended", "fee", "revoke", "retry"],
    "--smoke": ["local"],
}


class Gate:
    """After initial sync, pace by the actual encoded event size inside the lab.
    The gzip path is a continuous compression/decompression round trip. Applied
    after TLS receipt, before the agent reads. This does not emulate TCP loss.
    """

    def __init__(self, raw, lane, case, deadline, log):
        self.raw, self.lane, self.case, self.deadline, self.log = (
            raw,
            lane,
            case,
            deadline,
            log,
        )
        self.buffer = io.BytesIO()
        self.compress = zlib.compressobj(6, zlib.DEFLATED, 31)
        self.expand = zlib.decompressobj(31)

    def frame(self):
        line = self.raw.readline(api.MAX_BYTES + 8)
        if not line:
            raise ConnectionError
        if line == b": keepalive\n":
            assert self.raw.readline(2) == b"\n"
            return hub.BEAT
        if line == b"event: hold\n":
            assert (
                self.raw.readline(10) == b"data: {}\n" and self.raw.readline(2) == b"\n"
            )
            return hub.HOLD
        assert line.startswith(b"data: ") and self.raw.readline(2) == b"\n"
        msg = json.loads(line[6:])
        if self.lane.startswith("html"):
            return b"data: " + tls.render(msg) + b"\n\n"
        return line + b"\n"

    def receive(self):
        original = self.frame()
        start = tls.ms()
        kind = (
            "beat"
            if original == hub.BEAT
            else "hold"
            if original == hub.HOLD
            else "delta"
            if original.startswith(b"data: [2,")
            else "full"
        )
        if self.lane.endswith("_gz"):
            sent = self.compress.compress(original) + self.compress.flush(
                zlib.Z_SYNC_FLUSH
            )
            packet = self.expand.decompress(sent)
            assert packet == original
        else:
            sent = packet = original
        data = kind in ("full", "delta")
        n = sum(e[0] in ("full", "delta") for e in self.log)
        rate = RATES.get(self.case, 0)
        record = [kind, start, len(original), len(sent), "ok", None]
        self.log.append(record)
        if data and n == 1:
            if self.case == "gap":
                record[4:] = ["skip", tls.ms()]
                return self.receive()
            if self.case in ("disconnect", "ended"):
                if self.case == "ended":
                    wait(self.deadline + 0.06)
                record[4:] = ["close", tls.ms()]
                raise ConnectionError("test interruption")
        if n and rate:
            complete = time.time() + len(sent) / rate
            wait(min(complete, self.deadline + 0.25))
            if complete > self.deadline + 0.25:
                # This event cannot be delivered before the trial stops.
                record[4:] = ["late", tls.ms()]
                raise Finished
        record[-1] = tls.ms()
        if data and self.lane.startswith("html"):
            return hub.encode(tls.unpack(packet[6:-2]))
        return packet

    def readline(self, size):
        row = self.buffer.readline(size)
        if row:
            return row
        self.buffer = io.BytesIO(self.receive())
        return self.buffer.readline(size)


class Finished(Exception):
    pass


def worker():
    assert os.environ["DBUS_SESSION_BUS_ADDRESS"].startswith(
        "unix:path=/tmp/offer-screen-"
    )
    port, stream, lane, folder, first, end, case = json.load(sys.stdin)
    events, reads, trace = [], [], []
    os.environ["SSL_CERT_FILE"] = tls.CERT
    api.wire.connect = tls.route(stream)

    @contextmanager
    def connect():
        delta = lane.startswith("delta")
        with (app.open_stream if delta else sb.open_stream)(tls.SITE) as response:
            gate = Gate(response.stream if delta else response, lane, case, end, trace)
            if delta:
                response.stream = gate
                yield response
            else:
                yield gate

    def fetch(path):
        before = tls.ms()
        with patch.object(api.wire, "connect", tls.route(port)):
            page = api.transport(tls.SITE, path)
        reads.append([before, tls.ms(), page.at, len(page.items), page.items.get(10)])
        return page

    def emit(event):
        events.append([tls.ms(), event])

    with sb.ops.state(folder, tls.SITE) as db:
        wait(first)
        try:
            sb.listen(
                db,
                connect,
                fetch,
                emit,
                api.wire.desktop,
                stop=lambda: time.time() >= end + 0.26,
            )
        except Finished:
            pass
    print(json.dumps({"reads": reads, "events": events, "trace": trace}))


def trial(stack, site, bridge, screens, case):
    run, _, _, ids, directory = site
    port, entries, _ = bridge
    uid = ids[0]
    assert uid == 10
    run("terms", id=uid, sale=None, stock=7, shipping=5000)
    entries.clear()
    folders = {k: "/tmp/" + case + "-" + k for k in LANES}
    adds = {}
    initial = api.read(lambda path: api.transport(tls.SITE, path), api.CATALOG)
    assert len(initial.items) == 101
    for lane in LANES:
        with sb.ops.state(folders[lane], tls.SITE) as db:
            adds[lane] = api.enroll(
                db,
                [{"id": uid, "sku": "CL-01", "budget": 100000, "hours": 24}],
                initial,
                time.time(),
            )
    start = int(time.time() + 4.95)
    first = start - 2.3
    end = start + 3
    calls = []
    injected = []
    updates = []

    def read():
        before = tls.ms()
        page = api.transport(tls.SITE, api.BULLETIN)
        calls.append([before, tls.ms(), page.at, len(page.items), page.items.get(uid)])
        if case == "retry" and uid in page.items and not injected:
            injected.append(["hold", tls.ms()])
            raise OSError("discarded response")
        return page

    server = stack.enter_context(
        compact.service(directory, read, interval=300, wait=0.12, heartbeat=0.55)
    )
    agents = {}
    order = tuple(reversed(LANES)) if sys.argv[1] == "--mirror" else LANES
    for lane in order:
        p = stack.enter_context(
            subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "optional.catch_renew_compact_live",
                    "worker",
                ],
                env=screens[lane].env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
            )
        )
        json.dump(
            [port, server.server_address[1], lane, folders[lane], first, end, case],
            p.stdin,
        )
        p.stdin.close()
        agents[lane] = p
    assert time.time() < first - 0.2
    wait(start - 1.25)
    assert calls and calls[0][3] == 100

    def change(**params):
        before = tls.ms()
        run("terms", **params)
        updates.append([before, tls.ms(), params])

    if case == "gap":
        change(id=ids[1], sale=97000)
        wait(start - 0.43)
        assert len(calls) == 2
    if case == "revoke":
        for k in LANES:
            with sb.ops.state(folders[k], tls.SITE) as db:
                assert sb.ops.remove(db, uid) == 1
        injected.append(["revoked", tls.ms()])

    def change_price():
        wait(start + 0.1)
        change(
            id=uid,
            sale=95000,
            start=start,
            end=end,
            shipping=5001 if case == "fee" else 5000,
        )

    thread = threading.Thread(target=change_price)
    thread.start()
    samples = []
    wait(start - 0.3)
    while time.time() < end + 0.51:
        samples.append([tls.ms(), *[screens[k].state() for k in LANES]])
        time.sleep(0.032)
    thread.join()
    replies = {}
    for lane, p in agents.items():
        assert p.wait(timeout=15) == 0
        replies[lane] = json.load(p.stdout)
    print(
        case,
        [replies[k]["events"][-1][1]["status"] for k in LANES],
        len(calls),
        {x for f in samples for x in f[1:]},
        file=sys.stderr,
        flush=True,
    )
    return {
        "case": case,
        "start": start,
        "end": end,
        "uid": uid,
        "adds": adds,
        "updates": updates,
        "injected": injected,
        "requests": entries.copy(),
        "calls": calls,
        "agents": replies,
        "frames": samples,
    }


def main():
    assert tls.private()
    if sys.argv[1:] == ["worker"]:
        worker()
        return
    assert (
        not {"DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS"}
        & os.environ.keys()
    )
    with ExitStack() as stack:
        screens = {k: stack.enter_context(nd.desktop()) for k in LANES}
        images = [calibrate(s) for s in screens.values()]
        assert all(img == images[0] for img in images)
        site = stack.enter_context(shop(101))
        bridge = stack.enter_context(tls.bridge(*site[1:3]))
        os.environ["SSL_CERT_FILE"] = tls.CERT
        api.wire.connect = tls.route(bridge[0])
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(tls.CERT, tls.KEY)

        def accept(server):
            sock, address = server.socket.accept()
            sock.settimeout(4)
            return ctx.wrap_socket(sock, server_side=True), address

        stack.enter_context(patch.object(hub.Server, "get_request", accept))
        when = int(time.time())
        site[0]("terms", ids=site[3][1:], sale=98000, start=when - 120, end=when + 3600)
        records = []
        for name in GROUPS[sys.argv[1]]:
            with ExitStack() as scope:
                records.append(trial(scope, site, bridge, screens, name))
        print(
            json.dumps(
                {
                    "versions": site[0]("versions"),
                    "tls": bridge[-1],
                    "pixels": screens["html"].templates,
                    "templates": images[0],
                    "records": records,
                },
                separators=(",", ":"),
            )
        )


if __name__ == "__main__":
    main()
