"""Loopback-only Signal study. Count actual TLS records at the merchant socket.

One host per arm, one frozen Sync application shared by that host's workers.
Read stats after disabling the origin and draining its workers for final numbers.
"""

import io
import re
import select
import socket
import socketserver
import ssl
import subprocess
import tempfile
import threading
import time
from collections import deque
from contextlib import contextmanager, suppress
from http.server import BaseHTTPRequestHandler
from pathlib import Path

from tools import offerwatch_catch_sync as wire
from tools.offerwatch_catch_sync_lab import Station

need, wake = wire.need, wire.wake
HOST = "127.0.0.1"
COUNTERS = [
    "rx",
    "tx",
    "connections",
    "peak",
    "offline",
    "sync",
    "busy",
    "revision",
    "events",
    "check",
    "bad",
    "frames",
    "max_subscribers",
    "pulses",
    "published",
    "dropped",
    "doubled",
    "echoes",
    "overflow",
    "errors",
]


class _TLS(io.RawIOBase):
    """Move ciphertext through the accepted TCP socket, plaintext through HTTP."""

    def __init__(self, sock, service):
        self.sock, self.service = sock, service
        self.incoming, self.outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
        self.session = service.context.wrap_bio(
            self.incoming, self.outgoing, server_side=True
        )
        self.drive(self.session.do_handshake)

    def readable(self):
        return True

    def writable(self):
        return True

    def send_pending(self):
        while self.outgoing.pending:
            buf = memoryview(self.outgoing.read())
            while buf:
                n = self.sock.send(buf)
                if not n:
                    raise ConnectionError
                self.service.count("tx", n)
                buf = buf[n:]

    def drive(self, op, *args):
        while True:
            try:
                return op(*args)
            except ssl.SSLWantReadError:
                pass
            finally:
                self.send_pending()
            data = self.sock.recv(65536)
            if not data:
                raise EOFError
            self.service.count("rx", len(data))
            self.incoming.write(data)

    def readinto(self, buf):
        try:
            return self.drive(self.session.read, len(buf), buf)
        except EOFError:
            return 0

    def write(self, buf):
        rest = memoryview(buf)
        while rest:
            n = self.drive(self.session.write, rest)
            if not n:
                raise ConnectionError
            rest = rest[n:]
        return len(buf)


class _HTTP(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def setup(self):
        self.service = self.server.service
        self.connection = self.request
        self.request.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.request.settimeout(8)
        self.wfile = _TLS(self.request, self.service)
        self.rfile = io.BufferedReader(self.wfile)

    def log_message(self, *args):
        pass

    def handle_one_request(self):
        super().handle_one_request()
        self.request.settimeout(180)
        self.service.mark()

    def reject(self):
        self.service.count("bad")
        self.close_connection = True
        self.reply(400, "text/plain", b"")

    def reply(self, status, mime, body):
        self.send_response_only(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def allowed(self):
        return self.request_version == "HTTP/1.1" and not any(
            key in self.headers
            for key in (
                "Cookie",
                "Authorization",
                "Transfer-Encoding",
                "Content-Encoding",
                "Expect",
            )
        )

    def do_GET(self):
        if not self.allowed() or "Content-Length" in self.headers:
            return self.reject()
        if self.path == "/revision":
            self.service.count("revision")
            with self.service.lock:
                revision = self.service.revision
            self.reply(200, "text/plain", f"{revision}\n".encode("ascii"))
        elif self.path == "/events":
            self.service.count("events")
            self.stream()
        else:
            self.reject()

    def stream(self):
        self.close_connection = True
        self.send_response_only(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        s = self.service
        peer = select.poll()
        peer.register(self.request, select.POLLIN)
        with s.subscribe(self.request) as queue:
            while True:
                with s.lock:
                    if not queue and self.request in s.streams:
                        s.lock.wait(0.5)
                    if self.request not in s.streams:
                        return
                    revision = queue.popleft() if queue else None
                # A stream has no more client input. Readability signals closure.
                if peer.poll(0):
                    return
                if revision is not None:
                    self.wfile.write(
                        f"id: {revision}\ndata: {revision}\n\n".encode("ascii")
                    )
                    s.count("frames")
                s.mark()

    def do_POST(self):
        if not self.allowed() or self.path not in (wire.ROUTE, "/check"):
            return self.reject()
        lengths = self.headers.get_all("Content-Length", [])
        if (
            self.headers.get_all("Content-Type") != ["application/json"]
            or len(lengths) != 1
            or not re.fullmatch(r"[1-9][0-9]{0,3}", lengths[0])
            or int(lengths[0]) > (512 if self.path == wire.ROUTE else 4096)
        ):
            return self.reject()
        size = int(lengths[0])
        data = self.rfile.read(size)
        if len(data) != size:
            return self.reject()
        if self.path == wire.ROUTE:
            self.service.count("sync")
            self.sync(data)
            return
        self.service.count("check")
        try:
            obj = wake.decode(data)
            need(type(obj) is dict)
            result = self.service.checkout(obj)
            need(type(result) is dict)
            encoded = wake.encode(result)
            need(len(encoded) <= 4096)
        except wire.ERRORS:
            return self.reject()
        self.reply(200, "application/json", encoded)

    def sync(self, data):
        env = {
            "wsgi.url_scheme": "https",
            "wsgi.input": io.BytesIO(data),
            "REQUEST_METHOD": "POST",
            "PATH_INFO": self.path,
            "CONTENT_TYPE": self.headers["Content-Type"],
            "CONTENT_LENGTH": self.headers["Content-Length"],
            "HTTP_CACHE_CONTROL": self.headers.get("Cache-Control"),
        }
        response = []
        (body,) = self.service.app(
            env, lambda status, headers: response.append((status, dict(headers)))
        )
        ((status, headers),) = response
        code = int(status[:3])
        if code == 503:
            self.service.count("busy")
        elif code != 200:
            self.service.count("bad")
        need(
            headers["Content-Length"] == str(len(body))
            and headers["Cache-Control"] == "no-store"
        )
        self.reply(code, headers["Content-Type"], body)


class _Server(socketserver.ThreadingTCPServer):
    request_queue_size = 128
    daemon_threads = True

    def process_request_thread(self, request, client_address):
        s = self.service
        s.local.clock = time.thread_time_ns()
        with s.lock:
            online = s.enabled
            s.sockets.add(request)
            s.count("connections")
            s.metrics["peak"] = max(s.metrics["peak"], len(s.sockets))
        try:
            if online:
                self.finish_request(request, client_address)
            else:
                s.count("offline")
                request.settimeout(0.5)
                # Charge a failed dial its TLS ClientHello bytes.
                s.count("rx", len(request.recv(65536)))
        except (EOFError, OSError):
            pass
        except (
            RuntimeError,
            AssertionError,
            TypeError,
            ValueError,
            KeyError,
            IndexError,
        ):
            s.count("errors")
        finally:
            self.shutdown_request(request)
            with s.lock:
                s.mark()
                s.sockets.discard(request)
                if not s.sockets:
                    s.lock.notify_all()


class _Service(Station):
    def __init__(self, series, port, ca, context, app, checkout):
        super().__init__(series, port, ca)
        self.context, self.app, self.checkout = context, app, checkout
        self.lock = threading.Condition()
        self.local = threading.local()
        self.metrics = dict.fromkeys(COUNTERS, 0)
        self.cpu_ns = 0
        self.revision = 0
        self.sockets = set()
        self.streams = {}
        self.enabled = True

    def count(self, field, n=1):
        with self.lock:
            self.metrics[field] += n

    def mark(self):
        now = time.thread_time_ns()
        with self.lock:
            self.cpu_ns += now - self.local.clock
            self.local.clock = now

    def stats(self):
        with self.lock:
            return self.metrics | {
                "bytes": self.metrics["rx"] + self.metrics["tx"],
                "cpu_us": self.cpu_ns // 1000,
                "open": len(self.sockets),
                "subscribers": len(self.streams),
            }

    def online(self, flag):
        need(type(flag) is bool)
        with self.lock:
            self.enabled = flag
            if not flag:
                self.streams.clear()
                for sock in self.sockets:
                    with suppress(OSError):
                        sock.shutdown(socket.SHUT_RDWR)
                self.lock.notify_all()

    def drain(self, timeout=4):
        with self.lock:
            return self.lock.wait_for(lambda: not self.sockets, timeout)

    @contextmanager
    def subscribe(self, sock):
        with self.lock:
            queue = deque([self.revision], maxlen=256)
            if self.enabled:
                self.streams[sock] = queue
                self.metrics["max_subscribers"] = max(
                    self.metrics["max_subscribers"], len(self.streams)
                )
        try:
            yield queue
        finally:
            with self.lock:
                self.streams.pop(sock, None)

    def broadcast(self):
        for queue in self.streams.values():
            if len(queue) == queue.maxlen:
                self.metrics["overflow"] += 1
            queue.append(self.revision)
        self.lock.notify_all()

    def publish(self, revision, mode="normal"):
        wake.positive(revision, wake.ring.follow.MAX_LINES)
        need(mode in ("normal", "drop", "double"))
        with self.lock:
            need(revision >= self.revision)
            self.revision = revision
            self.count("published")
            if mode == "drop":
                self.count("dropped")
                return
            self.broadcast()
            if mode == "double":
                self.count("doubled")
                self.broadcast()

    def pulse(self):
        with self.lock:
            self.count("pulses")
            self.broadcast()

    def echo(self):
        with self.lock:
            self.count("echoes")
            self.broadcast()


@contextmanager
def host(series, public_path, checkout):
    """Offer a temporary numeric origin. No public interface or external credentials."""
    app = wire.application(series, public_path)
    with tempfile.TemporaryDirectory() as folder:
        cert, key = Path(folder) / "lab.pem", Path(folder) / "key.pem"
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-nodes",
                "-newkey",
                "rsa:2048",
                "-keyout",
                key,
                "-out",
                cert,
                "-days",
                "1",
                "-subj",
                "/CN=localhost",
                "-addext",
                "subjectAltName=IP:127.0.0.1",
                "-addext",
                "basicConstraints=critical,CA:FALSE",
                "-addext",
                "keyUsage=critical,digitalSignature,keyEncipherment",
                "-addext",
                "extendedKeyUsage=serverAuth",
            ],
            capture_output=True,
            check=True,
            timeout=15,
        )
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        with _Server((HOST, 0), _HTTP) as server:
            service = _Service(
                series,
                server.server_address[1],
                cert.read_bytes(),
                context,
                app,
                checkout,
            )
            server.service = service
            worker = threading.Thread(
                target=server.serve_forever, args=(0.04,), daemon=True
            )
            worker.start()
            try:
                yield service
            finally:
                service.online(False)
                server.shutdown()
                worker.join()
                need(service.drain())
