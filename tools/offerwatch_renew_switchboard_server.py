"""Research origin-side SSE bridge for an explicitly public Bulletin, loopback only."""

import http.client
import json
import queue
import socket
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import offerwatch_renew_bulletin as api
from .offerwatch_renew_bulletin_host import private
from .offerwatch_renew_watchlist import fresh, require

STREAM = "/offerwatch/stream"
HOLD = b"event: hold\ndata: {}\n\n"
BEAT = b": keepalive\n\n"
MAX_CONNECTIONS = 256


def stamp(folder):
    # A tick has no authority over price. Do not follow links or parse its contents.
    try:
        info = (folder / "tick").lstat()
    except OSError:
        return None
    return info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size


def encode(page):
    require(not page.more)
    raw = json.dumps(
        {
            "v": 1,
            "at": page.at,
            "items": list(page.items.values()),
            "next": page.next,
            "more": False,
        },
        separators=(",", ":"),
        allow_nan=False,
    ).encode()
    # One complete, validated world-readable view. No diffs, replay cache or buyer IDs.
    api.parse(raw, api.BULLETIN)
    return b"data: " + raw + b"\n\n"


class Fanout:
    def __init__(self, directory, fetch, interval, wait, heartbeat):
        self.folder = private(directory)
        self.fetch = fetch
        require(0.1 <= interval <= 3600 and 0 <= wait <= 1 and 0.05 <= heartbeat <= 30)
        self.interval = interval
        self.wait = wait
        self.heartbeat = heartbeat
        self.stop = threading.Event()
        self.lock = threading.Condition()
        self.clients = set()
        self.joined = set()

    @contextmanager
    def subscribe(self):
        inbox = queue.Queue(maxsize=1)
        with self.lock:
            self.clients.add(inbox)
            self.joined.add(inbox)
            self.lock.notify()
        try:
            yield inbox
        finally:
            with self.lock:
                self.clients.discard(inbox)
                self.joined.discard(inbox)
                self.lock.notify()

    def publish(self, group, packet):
        for inbox in group:
            try:
                inbox.get_nowait()
            except queue.Empty:
                pass
            inbox.put_nowait(packet)

    def loop(self):
        previous = last = None
        due = 0
        misses = 0
        while not self.stop.is_set():
            with self.lock:
                if not self.clients:
                    self.lock.wait(timeout=0.25)
                    continue
                changed = stamp(self.folder) != previous
                if not changed and not self.joined and time.monotonic() < due:
                    self.lock.wait(timeout=min(0.025, max(0, due - time.monotonic())))
                    continue
            # Fixed coalescing window: a continuous burst cannot move the deadline.
            if self.wait and self.stop.wait(self.wait):
                return
            with self.lock:
                group = tuple(self.clients)
                joins = self.joined
                self.joined = set()
            if not group:
                continue
            before = previous
            previous = stamp(self.folder)
            sent = time.time()
            moment = time.monotonic()
            try:
                page = self.fetch()
                packet = encode(page)
                now = time.time()
                fresh(sent, page.at, now)
                if stamp(self.folder) != previous:
                    # A simultaneous commit invalidated the in-flight read.
                    due = 0
                    continue
                # Joins still require a fresh read. Keep unchanged views private to the
                # joiners unless a tick, a scheduled refresh or a recovery also occurred.
                view = page.items, page.next
                if (
                    joins
                    and not misses
                    and previous == before
                    and moment < due
                    and view == last
                ):
                    self.publish(joins, packet)
                    continue
                last = view
                due = moment + min(
                    self.interval,
                    max(0, page.next + 0.35 - sent) if page.next else self.interval,
                )
                misses = 0
            except (
                ValueError,
                TypeError,
                http.client.HTTPException,
                OSError,
                RecursionError,
            ):
                misses += 1
                due = time.monotonic() + min(self.interval, 2 ** min(5, misses - 1))
                packet = HOLD
            self.publish(group, packet)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def do_GET(self):
        self.close_connection = True
        if (
            self.path != STREAM
            or self.headers.get("Content-Length", "0") != "0"
            or any(
                k in self.headers
                for k in (
                    "Transfer-Encoding",
                    "Cookie",
                    "Authorization",
                    "Cart-Token",
                    "Nonce",
                )
            )
        ):
            self.send_error(400)
            return
        board = self.server.fanout
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "private, no-store, no-transform")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("Connection", "close")
            self.end_headers()
            with board.subscribe() as inbox:
                while not board.stop.is_set():
                    try:
                        packet = inbox.get(timeout=board.heartbeat)
                    except queue.Empty:
                        packet = BEAT
                    self.wfile.write(packet)
                    self.wfile.flush()
        except OSError:
            return


class Server(ThreadingHTTPServer):
    request_queue_size = 256
    daemon_threads = True

    def __init__(self, port, fanout):
        self.fanout = fanout
        self.slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
        super().__init__(("127.0.0.1", port), Handler)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            request.settimeout(3)
            request.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


@contextmanager
def service(directory, fetch, port=0, interval=300, wait=0.08, heartbeat=2):
    fanout = Fanout(directory, fetch, interval, wait, heartbeat)
    with Server(port, fanout) as server:
        worker = threading.Thread(target=fanout.loop, daemon=True)
        serving = threading.Thread(
            target=server.serve_forever, args=(0.05,), daemon=True
        )
        worker.start()
        serving.start()
        try:
            yield server
        finally:
            fanout.stop.set()
            with fanout.lock:
                fanout.lock.notify_all()
            server.shutdown()
            serving.join(timeout=2)
            worker.join(timeout=6)
