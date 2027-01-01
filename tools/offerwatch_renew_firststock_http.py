"""One public HTTP origin over a local Unix socket, scoped to fixed product groups."""

import http.client
import http.server
import socket
import socketserver
import threading
from contextlib import contextmanager

from . import offerwatch_renew_firststock_public as public


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        style, _, key = self.path[1:].partition("/")
        if (
            style not in public.MEDIA
            or self.path != "/" + style + "/" + key
            or self.server.hint is None
            or key not in self.server.hint
        ):
            self.send_error(404)
            return
        value = public.response(
            self.server.hint[key], style, self.headers.get("If-None-Match")
        )
        buf = value["body"].encode()
        self.send_response_only(value["status"])
        self.send_header("ETag", value["etag"])
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Type", value["media"] + "; charset=utf-8")
        if value["status"] == 200:
            self.send_header("Content-Length", str(len(buf)))
        self.end_headers()
        if buf:
            self.wfile.write(buf)


class Buffer:
    def __init__(self, raw):
        self.raw = raw

    def makefile(self, *args, **kwargs):
        from io import BytesIO

        return BytesIO(self.raw)


def get(path, style, match=None, group=0):
    public.need(style in public.MEDIA and type(group) is int and 0 <= group < 1000)
    lines = [f"GET /{style}/{group} HTTP/1.0", "Host: offerwatch.invalid"]
    if match is not None:
        public.need(public.re.fullmatch('"[a-f0-9]{64}"', match))
        lines.append("If-None-Match: " + match)
    req = ("\r\n".join(lines) + "\r\n\r\n").encode("ascii")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(3)
        sock.connect(str(path))
        sock.sendall(req)
        raw = b""
        while chunk := sock.recv(16384):
            raw += chunk
            public.need(len(raw) <= 4_200_000)
    with http.client.HTTPResponse(Buffer(raw)) as r:
        r.begin()
        public.need(r.status in (200, 304) and r.headers["Cache-Control"] == "no-cache")
        body = r.read().decode()
        public.need(
            r.headers["Content-Type"] == public.MEDIA[style] + "; charset=utf-8"
        )
        result = {
            "status": r.status,
            "media": public.MEDIA[style],
            "etag": r.headers["ETag"],
            "body": body,
        }
    return result, {"sent": len(req), "received": len(raw), "body": len(body.encode())}


@contextmanager
def serve(path):
    with socketserver.UnixStreamServer(str(path), Handler) as server:
        server.hint = None
        runner = threading.Thread(
            target=server.serve_forever, args=(0.05,), daemon=True
        )
        runner.start()
        try:
            yield server
        finally:
            server.shutdown()
            runner.join()
