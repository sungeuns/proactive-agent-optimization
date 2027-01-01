"""Optional continuous gzip for public messages. Flush after every SSE event."""

import http.client
import ssl
import threading
import zlib
from contextlib import contextmanager

from . import offerwatch_renew_bulletin as api
from . import offerwatch_renew_compact_codec as codec
from . import offerwatch_renew_compact_server as server
from . import offerwatch_renew_switchboard as board
from . import offerwatch_renew_switchboard_server as hub
from . import offerwatch_renew_watchlist as wire


class Writer:
    def __init__(self, raw):
        self.raw = raw
        self.z = zlib.compressobj(6, zlib.DEFLATED, 31)

    def write(self, data):
        self.raw.write(self.z.compress(data) + self.z.flush(zlib.Z_SYNC_FLUSH))
        return len(data)

    @property
    def closed(self):
        return self.raw.closed

    def flush(self):
        self.raw.flush()

    def close(self):
        if self.closed:
            return
        try:
            self.raw.write(self.z.flush(zlib.Z_FINISH))
        except OSError:
            pass
        finally:
            self.raw.close()


class Handler(server.Handler):
    def send_response(self, code, message=None):
        self.gzip = code == 200 and self.headers.get_all("Accept-Encoding") == ["gzip"]
        super().send_response(code, message)

    def end_headers(self):
        self.send_header("Vary", "Accept-Encoding")
        if self.gzip:
            self.send_header("Content-Encoding", "gzip")
        super().end_headers()
        if self.gzip:
            self.wfile = Writer(self.wfile)


@contextmanager
def service(directory, fetch, port=0, interval=300, wait=0.08, heartbeat=2):
    board_state = server.Fanout(directory, fetch, interval, wait, heartbeat)
    with hub.Server(port, board_state) as httpd:
        httpd.RequestHandlerClass = Handler
        worker = threading.Thread(target=board_state.loop, daemon=True)
        serving = threading.Thread(
            target=httpd.serve_forever, args=(0.05,), daemon=True
        )
        worker.start()
        serving.start()
        try:
            yield httpd
        finally:
            board_state.stop.set()
            with board_state.lock:
                board_state.lock.notify_all()
            httpd.shutdown()
            serving.join(timeout=2)
            worker.join(timeout=6)


class Reader:
    """Bound both the output buffer and bytes consumed before a line appears."""

    def __init__(self, response):
        self.response = response
        self.z = zlib.decompressobj(31)
        self.buf = b""
        self.used = 0

    def readline(self, limit):
        wire.require(1 <= limit <= api.MAX_BYTES + 8)
        parts = []
        while limit:
            if not self.buf:
                wire.require(not self.z.eof)
                raw = self.z.unconsumed_tail or self.response.read1(8192)
                if not raw:
                    raise ConnectionError("gzip stream closed")
                try:
                    self.buf = self.z.decompress(raw, 8192)
                except zlib.error as error:
                    raise ValueError("invalid compressed stream") from error
                wire.require(not self.z.unused_data)
                self.used += len(raw) - len(self.z.unconsumed_tail)
                wire.require(self.used <= 2 * api.MAX_BYTES)
                if not self.buf:
                    continue
            cut = self.buf.find(b"\n", 0, limit)
            take = cut + 1 if cut >= 0 else min(len(self.buf), limit)
            parts.append(self.buf[:take])
            self.buf = self.buf[take:]
            limit -= take
            if cut >= 0:
                self.used = 0
                break
        return b"".join(parts)


@contextmanager
def response(origin, quiet, whole):
    conn = http.client.HTTPSConnection(
        wire.host(origin),
        timeout=35 if quiet else 6,
        context=ssl.create_default_context(),
    )
    conn._create_connection = wire.connect
    try:
        conn.request(
            "GET",
            hub.STREAM if whole else codec.PATH,
            headers={
                "Accept": "text/event-stream",
                "Cache-Control": "no-cache",
                "Accept-Encoding": "gzip",
            },
        )
        with conn.getresponse() as res:
            encoding = res.getheader("Content-Encoding", "identity")
            wire.require(encoding in ("gzip", "identity"))
            if encoding == "gzip":
                # Strip only the encoding we handle before validating all other headers.
                del res.headers["Content-Encoding"]
            board.header(res)
            yield Reader(res) if encoding == "gzip" else res
    finally:
        conn.close()
