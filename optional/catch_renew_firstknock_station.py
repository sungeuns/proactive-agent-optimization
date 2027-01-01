"""Single-client localhost SSE fixture. Observe file replacement, not the test writer."""

import ctypes
import http.client
import os
import queue
import select
import sys
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer

from . import catch_renew_firstknock_live as live

need = live.need
IN_MOVED_TO = 0x80


@contextmanager
def observe(folder):
    need(sys.platform == "linux")
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    need(fd >= 0)
    try:
        need(libc.inotify_add_watch(fd, os.fsencode(folder), IN_MOVED_TO) >= 0)
        yield fd
    finally:
        os.close(fd)


class Inbox:
    def __init__(self):
        self.messages = []
        self.items = queue.Queue()

    def next(self, timeout):
        try:
            return self.items.get(timeout=timeout)
        except queue.Empty:
            return None

    def until(self, marker):
        close = time.monotonic() + 3
        while time.monotonic() < close:
            e = self.next(0.25)
            if e and e["body"] == marker:
                return e
        raise TimeoutError("Missing marker event")


@contextmanager
def stream(shop):
    inbox = Inbox()
    done = threading.Event()
    sent = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            need(self.path == "/changes" and self.client_address[0] == "127.0.0.1")
            with observe(shop.path.parent) as fd:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                previous = None
                while not done.is_set():
                    if previous is not None:
                        if not select.select([fd], [], [], 0.1)[0]:
                            continue
                        os.read(fd, 65536)
                    body = shop.stamp()
                    if body and body != previous:
                        data = b"data: " + body.encode("ascii") + b"\n"
                        sent.append(
                            {"sent": live.now(), "bytes": len(data), "body": body}
                        )
                        self.wfile.write(data)
                        self.wfile.flush()
                        previous = body

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        owner = threading.Thread(target=server.handle_request, daemon=True)
        owner.start()
        httpc = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=30)
        httpc.request("GET", "/changes", headers={"Accept": "text/event-stream"})
        response = httpc.getresponse()
        need(
            response.status == 200
            and response.getheader("Content-Type") == "text/event-stream"
        )

        def receive():
            while True:
                line = response.readline(530)
                if not line:
                    break
                need(line.startswith(b"data: ") and response.readline(2) == b"\n")
                body = line[6:].decode("ascii")
                event = {"body": body, "at": live.now()}
                inbox.messages.append(event)
                inbox.items.put(event)

        reader = threading.Thread(target=receive, daemon=True)
        reader.start()
        try:
            yield inbox, sent
        finally:
            done.set()
            owner.join(timeout=2)
            reader.join(timeout=2)
            response.close()
            httpc.close()
            need(not reader.is_alive() and not owner.is_alive())
            need([e["body"] for e in sent] == [e["body"] for e in inbox.messages])
