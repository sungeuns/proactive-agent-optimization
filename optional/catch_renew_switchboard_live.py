"""Paired WooCommerce, HTTPS, SSE and Linux desktop trials inside an isolated netns."""

import json
import os
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_bulletin as api
from tools import offerwatch_renew_switchboard as sb
from tools import offerwatch_renew_switchboard_server as hub

from . import catch_renew_bulletin_tls as tls
from . import native_display as nd
from .catch_renew_switchboard_seller_lab import shop
from .catch_renew_watchlist_live import calibrate, wait

LANES = ("plain", "timed", "shared", "fast", "signal")
GROUPS = {
    "--main": ["scheduled", "instant", "early", "restock", "lower", "retry", "silent"],
    "--edges": ["cancel", "fee", "remove", "other", "race"],
    "--smoke": ["instant"],
}


def worker():
    assert os.environ["DBUS_SESSION_BUS_ADDRESS"].startswith(
        "unix:path=/tmp/offer-screen-"
    )
    port, stream, lane, folder, first, end = json.load(sys.stdin)
    events, reads = [], []
    os.environ["SSL_CERT_FILE"] = tls.CERT
    api.wire.connect = tls.route(stream or port)

    def emit(event):
        events.append([tls.ms(), event])

    def fetch(path):
        before = tls.ms()
        if stream:
            with patch.object(api.wire, "connect", tls.route(port)):
                page = api.transport(tls.SITE, path)
        else:
            page = tls.control(tls.PATHS[lane], port)
        reads.append([before, tls.ms(), page.at, page.next, list(page.items.values())])
        return page

    class Finished(Exception):
        pass

    def rest(seconds):
        wait(min(time.time() + seconds, end + 0.45))
        if time.time() >= end + 0.44:
            raise Finished

    with sb.ops.state(folder, tls.SITE) as db:
        wait(first)
        if stream:
            sb.listen(
                db,
                lambda: sb.open_stream(tls.SITE),
                fetch,
                emit,
                api.wire.desktop,
                stop=lambda: time.time() >= end + 0.45,
            )
        else:
            try:
                api.run(db, fetch, emit, 9, api.wire.desktop, sleep=rest)
            except Finished:
                pass
    print(json.dumps({"reads": reads, "events": events}))


def trial(stack, site, bridge, screens, case):
    run, _, _, ids, directory = site
    port, entries, _ = bridge
    uid = ids[0]
    run("terms", ids=ids, sale=None, stock=7, shipping=5000)
    entries.clear()
    folders = {k: "/tmp/" + case + "-" + k for k in LANES}
    adds = {}
    for k in LANES:
        with sb.ops.state(folders[k], tls.SITE) as db:
            page = api.read(lambda path: api.transport(tls.SITE, path), api.CATALOG)
            adds[k] = api.enroll(
                db,
                [{"id": uid, "sku": "CL-01", "budget": 100000, "hours": 24}],
                page,
                time.time(),
            )
    assert len(entries) == 5
    enroll = entries.copy()
    entries.clear()
    start = int(time.time() + 4.65)
    first = start - 1.9
    end = start + 4
    calls = {k: [] for k in LANES[2:]}
    injected = []
    captured = threading.Event()
    resume = threading.Event()
    updates = []

    def change(**kwargs):
        before = tls.ms()
        run("terms", **kwargs)
        updates.append([before, tls.ms(), kwargs])

    terms = {"sale": 95000, "start": start, "end": end}
    if case in ("scheduled", "restock", "cancel", "early"):
        initial = terms.copy()
        if case == "restock":
            initial["stock"] = 0
        if case == "early":
            initial.update(start=start + 7, end=end + 7)
        change(**initial)

    def reader(lane):
        def read():
            before = tls.ms()
            page = api.transport(tls.SITE, api.BULLETIN)
            calls[lane].append(
                [before, tls.ms(), page.at, page.next, list(page.items.values())]
            )
            if lane == "signal" and uid in page.items and not injected:
                if case == "retry":
                    injected.append(["lost", tls.ms()])
                    raise OSError("dropped response")
                if case == "race":
                    injected.append(["captured", tls.ms()])
                    captured.set()
                    assert resume.wait(2)
                    injected.append(["released", tls.ms()])
            return page

        return read

    silent = Path(stack.enter_context(tempfile.TemporaryDirectory()))
    ports = {}
    for lane in LANES[2:]:
        folder = directory if lane == "signal" and case != "silent" else silent
        server = stack.enter_context(
            hub.service(
                folder, reader(lane), interval=1 if lane == "fast" else 9, heartbeat=2
            )
        )
        ports[lane] = server.server_address[1]

    agents = {}
    for lane in LANES:
        user = stack.enter_context(
            subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "optional.catch_renew_switchboard_live",
                    "worker",
                ],
                env=screens[lane].env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
            )
        )
        json.dump([port, ports.get(lane), lane, folders[lane], first, end], user.stdin)
        user.stdin.close()
        agents[lane] = user
    assert time.time() < first - 0.1
    wait(start - 0.93)
    assert all(calls.values()) and len(entries) >= 5, (calls, entries)
    if case == "early":
        change(**terms)
    if case == "cancel":
        change(sale=None)
    if case == "remove":
        for folder in folders.values():
            with sb.ops.state(folder, tls.SITE) as db:
                assert sb.ops.remove(db, uid) == 1
        injected.append(["revoked", tls.ms()])

    def mutate():
        wait(start + 0.45)
        if case in ("scheduled", "early", "cancel"):
            return
        if case == "restock":
            wait(start + 1.45)
            change(stock=7)
            return
        if case == "fee":
            terms["shipping"] = 5001
        if case == "lower":
            terms["sale"] = 94000
        if case == "other":
            terms["id"] = ids[1]
        change(**terms)
        if case == "race":
            assert captured.wait(1.5)
            change(shipping=5001)
            resume.set()

    thread = threading.Thread(target=mutate)
    thread.start()
    samples = []
    wait(start - 0.48)
    while time.time() < end + 0.55:
        samples.append([tls.ms(), *[screens[k].state() for k in LANES]])
        time.sleep(0.034)
    thread.join()
    replies = {}
    for lane, p in agents.items():
        assert p.wait(timeout=10) == 0
        replies[lane] = json.load(p.stdout)
    assert all(not replies[k]["reads"] for k in LANES[2:])
    print(
        case,
        [v["events"][-1][1]["status"] for v in replies.values()],
        [len(v) for v in calls.values()],
        {x for f in samples for x in f[1:]},
        file=sys.stderr,
        flush=True,
    )
    return {
        "case": case,
        "uid": uid,
        "start": start,
        "end": end,
        "updates": updates,
        "fault": injected,
        "enroll": enroll,
        "adds": adds,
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
        site = stack.enter_context(shop(2))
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
        records = []
        for name in GROUPS[sys.argv[1]]:
            with ExitStack() as scope:
                records.append(trial(scope, site, bridge, screens, name))
        print(
            json.dumps(
                {
                    "versions": site[0]("versions"),
                    "tls": bridge[-1],
                    "pixels": screens["plain"].templates,
                    "templates": images[0],
                    "records": records,
                },
                separators=(",", ":"),
            )
        )


if __name__ == "__main__":
    main()
