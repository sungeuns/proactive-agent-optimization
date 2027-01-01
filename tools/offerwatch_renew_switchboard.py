"""OfferWatch Switchboard. Single same-origin public stream and local matching."""

import argparse
import http.client
import io
import sqlite3
import ssl
import sys
import tempfile
import time
from contextlib import contextmanager
from subprocess import TimeoutExpired

from . import offerwatch_renew_bulletin as api
from . import offerwatch_renew_bulletin_host as host
from . import offerwatch_renew_switchboard_server as hub
from . import offerwatch_renew_watchlist as wire
from . import offerwatch_renew_watchlist_agent as ops
from .offerwatch_renew_watchlist import require

NETWORK = (OSError, http.client.HTTPException, ValueError, RecursionError)


def header(response):
    h = response.headers
    require(response.status == 200 and len(h.get_all("Content-Type", [])) == 1)
    require(h.get_content_type() == "text/event-stream")
    require(h.get_content_charset("utf-8") == "utf-8")
    require(response.getheader("Content-Encoding", "identity") == "identity")
    require(response.getheader("Age", "0") == "0")
    require(
        "no-store"
        in [
            s.strip().lower()
            for s in response.getheader("Cache-Control", "").split(",")
        ]
    )
    require(all(k not in h for k in ("Set-Cookie", "Cart-Token", "Nonce", "Location")))


@contextmanager
def open_stream(origin, quiet=False):
    conn = http.client.HTTPSConnection(
        wire.host(origin),
        timeout=35 if quiet else 6,
        context=ssl.create_default_context(),
    )
    conn._create_connection = wire.connect
    try:
        conn.request(
            "GET",
            hub.STREAM,
            headers={"Accept": "text/event-stream", "Cache-Control": "no-cache"},
        )
        with conn.getresponse() as response:
            header(response)
            yield response
    finally:
        conn.close()


def frame(stream):
    """Narrow SSE profile. No event IDs, user-controlled retries or partial rows."""
    line = stream.readline(api.MAX_BYTES + 8)
    if not line:
        raise ConnectionError("stream ended")
    if line == b": keepalive\n":
        require(stream.readline(2) == b"\n")
        return "beat"
    if line == b"event: hold\n":
        require(stream.readline(10) == b"data: {}\n" and stream.readline(2) == b"\n")
        return "hold"
    require(
        line.startswith(b"data: ")
        and line.endswith(b"\n")
        and stream.readline(2) == b"\n"
    )
    page = api.parse(line[6:-1], api.BULLETIN)
    require(not page.more)
    return page


def match(db, page, emit, notify, clock):
    now = clock()
    # Include timestamp quantization in the freshness budget.
    wire.fresh(page.at, page.at, now)
    watches = {w["id"]: w for w in ops.pending(db, now) if w["added"] <= page.at}
    found = sorted(
        ops.candidates(page.items, page.at, watches.values(), now),
        key=lambda pair: (pair[1], pair[0].id),
    )
    if not found:
        emit({"status": "waiting", "as_of": page.at})
    for item, until in found:
        # A slow desktop must not consume later watches that we never attempt.
        # Take the write lock before checking the clock and original enrollment.
        with db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute(
                "SELECT id,sku,base,cap,added,until FROM watch WHERE id=?", (item.id,)
            ).fetchone()
            watch = watches[item.id]
            if current != tuple(
                watch[k] for k in ("id", "sku", "base", "cap", "added", "until")
            ):
                continue
            tick = clock()
            require(tick >= now, "clock moved backward")
            if tick >= min(page.at + 3, until - 0.55):
                status = "late"
            else:
                status = "candidate"
                db.execute("DELETE FROM watch WHERE id=?", (item.id,))
        if status == "candidate" and notify is not None:
            try:
                status = "submitted" if notify(item, until) else "unconfirmed"
            except (OSError, TimeoutExpired):
                status = "unconfirmed"
        emit(
            {
                "status": status,
                "id": item.id,
                "sku": item.sku,
                "total_krw": item.total,
                "until": until,
                "as_of": page.at,
            }
        )


def listen(
    db,
    connect,
    fetch,
    emit,
    notify=None,
    clock=time.time,
    sleep=time.sleep,
    stop=lambda: False,
):
    latest = 0

    def process(page):
        nonlocal latest
        if page.at < latest:
            emit({"status": "older"})
            return
        latest = page.at
        match(db, page, emit, notify, clock)

    failures = 0
    while not stop() and ops.pending(db, clock()):
        try:
            with connect() as stream:
                while not stop():
                    # Avoid a SQLite journal write for every idle heartbeat. Recheck
                    # watches under a write transaction at the actual decision.
                    if not db.execute(
                        "SELECT 1 FROM watch WHERE until>? LIMIT 1", (clock(),)
                    ).fetchone():
                        ops.pending(db, clock())
                        return
                    packet = frame(stream)
                    if packet == "beat":
                        continue
                    if packet == "hold":
                        # The shared reader retries. Avoid a direct request per listener.
                        emit({"status": "hold"})
                        continue
                    wire.fresh(packet.at, packet.at, clock())
                    process(packet)
                    failures = 0
        except NETWORK as exc:
            if str(exc) == "clock moved backward":
                raise
            if stop() or not ops.pending(db, clock()):
                return
            failures += 1
            delay = min(60, 2 ** min(6, failures - 1))
            emit({"status": "reconnect", "seconds": delay})
            try:
                page, _ = api.snapshot(fetch, clock)
                wire.fresh(page.at, page.at, clock())
            except NETWORK:
                emit({"status": "unavailable"})
            else:
                process(page)
            while delay and not stop() and ops.pending(db, clock()):
                sleep(min(delay, 5))
                delay -= min(delay, 5)


def commands(args):
    parser = argparse.ArgumentParser(
        description="OfferWatch Switchboard · public feed and local decisions"
    )
    subs = parser.add_subparsers(dest="action", required=True)
    serve = subs.add_parser("hub")
    serve.add_argument("origin")
    serve.add_argument("--directory", required=True)
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--seconds", type=int, default=300, metavar="30..3600")
    listen_cmd = subs.add_parser("listen")
    listen_cmd.add_argument("origin")
    listen_cmd.add_argument("--state", default=".offerwatch-bulletin")
    listen_cmd.add_argument("--events")
    listen_cmd.add_argument("--notify", action="store_true")
    for sub in (serve, listen_cmd):
        sub.add_argument(
            "--quiet",
            action="store_true",
            help="both endpoints must opt in for a 25s heartbeat and 35s socket timeout",
        )
    parsed = parser.parse_args(args)
    wire.host(parsed.origin)

    def fetch(path):
        return api.transport(parsed.origin, path)

    if parsed.action == "hub":
        wire.integer(parsed.port, 1024, 65535)
        wire.integer(parsed.seconds, 30, 3600)
        with hub.service(
            parsed.directory,
            lambda: fetch(api.BULLETIN),
            parsed.port,
            parsed.seconds,
            heartbeat=25 if parsed.quiet else 2,
        ) as server:
            host.cli.emit(
                {
                    "status": "loopback",
                    "port": server.server_address[1],
                    "path": hub.STREAM,
                }
            )
            server.fanout.stop.wait()
        return
    events = host.private(parsed.events, True) if parsed.events else None

    def emit(event):
        if events:
            host.pulse(events, event)
        else:
            host.cli.emit(event)

    with ops.state(parsed.state, parsed.origin) as db:
        listen(
            db,
            lambda: open_stream(parsed.origin, parsed.quiet),
            fetch,
            emit,
            wire.desktop if parsed.notify else None,
        )


def demo(emit=host.cli.emit):
    """No network, notification bus, credentials or persistent state."""
    origin = "https://shop.invalid"
    base = 1800000000
    regular = wire.Item(1, "CL-01", 120000, 120000, 5000, True, None, None, None)
    sale = regular._replace(live=95000, sale=95000, start=base + 3, end=base + 7)

    def unavailable(path):
        raise AssertionError("offline replay should not need a retry")

    with tempfile.TemporaryDirectory() as d, ops.state(d, origin) as db:
        emit(
            api.enroll(
                db,
                [{"id": 1, "sku": regular.sku, "budget": 100000, "hours": 1}],
                api.Page(base, {1: regular}, None, False),
                base + 0.2,
            )
        )
        stream = io.BytesIO(
            hub.encode(api.Page(base + 1, {}, None, False))
            + hub.BEAT
            + hub.HOLD
            + hub.encode(api.Page(base + 3, {1: sale}, None, False))
        )
        listen(db, lambda: stream, unavailable, emit, clock=lambda: base + 3.25)


def main():
    if sys.argv[1:] in ([], ["demo"]):
        demo()
        return 0
    if sys.argv[1:2] in (["--help"], ["-h"]):
        print("Switchboard · hub | listen | config | serve | signal-demo | relay")
    if sys.argv[1:2] not in (["hub"], ["listen"]):
        return host.main()
    try:
        commands(sys.argv[1:])
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, sqlite3.Error):
        print("Check origin, local directory, clock and permissions.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
