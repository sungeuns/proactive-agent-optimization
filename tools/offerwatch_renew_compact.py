"""Switchboard Compact pilot. A new connection always starts from a current view."""

import argparse
import http.client
import io
import sqlite3
import ssl
import sys
import tempfile
from contextlib import contextmanager

from . import offerwatch_renew_bulletin as api
from . import offerwatch_renew_compact_codec as codec
from . import offerwatch_renew_compact_server as server
from . import offerwatch_renew_compact_transport as transport
from . import offerwatch_renew_switchboard as board
from . import offerwatch_renew_switchboard_server as hub
from . import offerwatch_renew_watchlist as wire


class Feed:
    """Pass validated complete snapshots to the existing consent and fallback loop."""

    def __init__(self, stream):
        self.stream = stream
        self.decoder = codec.Decoder()
        self.buf = io.BytesIO()

    def readline(self, n):
        line = self.buf.readline(n)
        if line:
            return line
        view = self.decoder.read(self.stream)
        if view == "beat":
            packet = hub.BEAT
        elif view == "hold":
            packet = hub.HOLD
        else:
            packet = hub.encode(view)
        self.buf = io.BytesIO(packet)
        return self.buf.readline(n)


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
            codec.PATH,
            headers={"Accept": "text/event-stream", "Cache-Control": "no-cache"},
        )
        with conn.getresponse() as response:
            board.header(response)
            yield Feed(response)
    finally:
        conn.close()


def demo(output=board.host.cli.emit):
    start = 1800000000
    origin = "https://shop.invalid"
    initial = wire.Item(1, "CL-01", 120000, 120000, 5000, True, None, None, None)
    current = initial._replace(sale=95000, live=95000, start=start + 3, end=start + 10)
    other = current._replace(id=2, sku="CL-02", start=start - 4)
    before = api.Page(start + 1, {2: other}, None, False)
    middle = before._replace(at=start + 2)
    after = api.Page(start + 3, {1: current, 2: other}, None, False)
    for gap in [False, True]:
        packet = codec.full(1, before)
        if not gap:
            packet += codec.delta(2, middle, 1, before)
        packet += codec.delta(3, after, 2, middle)

        def deliver(event, gap=gap):
            output({"gap": gap, **event})

        with (
            tempfile.TemporaryDirectory() as folder,
            board.ops.state(folder, origin) as db,
        ):
            api.enroll(
                db,
                [{"id": 1, "sku": "CL-01", "budget": 100000, "hours": 24}],
                api.Page(start, {1: initial}, None, False),
                start + 0.2,
            )
            board.listen(
                db,
                lambda packet=packet: replay(packet),
                lambda path: after,
                deliver,
                clock=lambda: start + 3.2,
            )


@contextmanager
def replay(packet):
    with io.BytesIO(packet) as f:
        yield Feed(f)


@contextmanager
def compressed(origin, quiet=False, whole=False):
    with transport.response(origin, quiet, whole) as response:
        yield response if whole else Feed(response)


def run(args):
    parser = argparse.ArgumentParser(
        description="Compact · one public subscription for a private watch list"
    )
    sub = parser.add_subparsers(dest="action", required=True)
    sell = sub.add_parser("hub")
    sell.add_argument("--port", type=int, default=8765)
    sell.add_argument("--seconds", type=int, default=300, metavar="30..3600")
    sell.add_argument("--directory", required=True)
    use = sub.add_parser("listen")
    use.add_argument("--state", default=".offerwatch-bulletin")
    use.add_argument("--events")
    use.add_argument("--notify", action="store_true")
    use.add_argument(
        "--whole", action="store_true", help="use the original Switchboard endpoint"
    )
    for cmd in (sell, use):
        cmd.add_argument("origin")
        cmd.add_argument(
            "--gzip",
            action="store_true",
            help="enable continuous gzip on public responses when requested",
        )
        cmd.add_argument(
            "--quiet",
            action="store_true",
            help="25 s keepalive and 35 s timeout on both sides",
        )
    opt = parser.parse_args(args)
    wire.host(opt.origin)

    def fetch(path):
        return api.transport(opt.origin, path)

    if opt.action == "hub":
        wire.integer(opt.port, 1024, 65535)
        wire.integer(opt.seconds, 30, 3600)
        implementation = transport if opt.gzip else server
        with implementation.service(
            opt.directory,
            lambda: fetch(api.BULLETIN),
            opt.port,
            opt.seconds,
            heartbeat=25 if opt.quiet else 2,
        ) as live:
            board.host.cli.emit(
                {
                    "status": "loopback",
                    "port": live.server_address[1],
                    "paths": [hub.STREAM, codec.PATH],
                }
            )
            live.fanout.stop.wait()
        return
    events = board.host.private(opt.events, True) if opt.events else None

    def emit(event):
        if events:
            board.host.pulse(events, event)
        else:
            board.host.cli.emit(event)

    def opener(origin, quiet):
        if opt.gzip:
            return compressed(origin, quiet, opt.whole)
        use = board.open_stream if opt.whole else open_stream
        return use(origin, quiet)

    with board.ops.state(opt.state, opt.origin) as db:
        board.listen(
            db,
            lambda: opener(opt.origin, opt.quiet),
            fetch,
            emit,
            wire.desktop if opt.notify else None,
        )


def main():
    if sys.argv[1:2] in (["--help"], ["-h"]):
        print("Compact · hub | listen | config | serve | signal-demo | relay")
    if sys.argv[1:] in ([], ["demo"]):
        demo()
        return 0
    if sys.argv[1:2] not in (["listen"], ["hub"]):
        return board.host.main()
    try:
        run(sys.argv[1:])
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, sqlite3.Error):
        print("Check origin, private directories and clock.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
