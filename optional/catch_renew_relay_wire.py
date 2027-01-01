"""Loopback-only, metered TLS delivery of a seller-prepared public snapshot."""

import gzip
import hashlib
import http.client
import ssl
import threading
from contextlib import contextmanager

from . import catch_signal_lab as lab
from . import catch_signal_meter as meter

need = meter._check
HOST = lab.HOST
LIMIT = 512 * 1024


def packed(raw):
    need(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    return gzip.compress(raw, compresslevel=6, mtime=0)


class Handler(lab._HTTP):
    def do_GET(self):
        srv = self.service
        srv.count("check")
        if (
            self.path != "/public"
            or self.request_version != "HTTP/1.1"
            or self.headers.get("Accept-Encoding") != "gzip"
            or self.headers.get("Host") != f"{HOST}:{self.server.server_address[1]}"
            or not set(self.headers) <= {"Host", "Accept-Encoding", "If-None-Match"}
        ):
            self.reject()
            return
        body, tag = srv.current
        cached = self.headers.get("If-None-Match") == tag
        self.send_response_only(304 if cached else 200)
        self.send_header("ETag", tag)
        self.send_header("Cache-Control", "no-cache")
        if not cached:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if not cached:
            self.wfile.write(body)
        else:
            srv.count("revision")


class Reader:
    def __init__(self, context, port):
        self.conn = http.client.HTTPSConnection(HOST, port, context=context, timeout=4)
        self.tag = None
        self.raw = None

    def get(self, conditional=True):
        headers = {"Accept-Encoding": "gzip"}
        if conditional and self.tag:
            headers["If-None-Match"] = self.tag
        self.conn.request("GET", "/public", headers=headers)
        reply = self.conn.getresponse()
        body = reply.read(LIMIT + 1024)
        tag = reply.getheader("ETag")
        if reply.status == 304:
            need(conditional and self.raw and tag == self.tag and not body)
        else:
            need(reply.status == 200 and reply.getheader("Content-Encoding") == "gzip")
            need(
                tag == etag(body)
                and len(body) == int(reply.getheader("Content-Length"))
            )
            raw = gzip.decompress(body)
            need(len(raw) <= LIMIT)
            self.raw, self.tag = raw, tag
        return self.raw


def etag(body):
    return '"' + hashlib.sha256(body).hexdigest() + '"'


class Origin:
    def __init__(self, context, port, service):
        self.context = context
        self.port = port
        self.service = service
        self.readers = []

    def update(self, raw):
        data = packed(raw)
        self.service.current = data, etag(data)
        return len(data)

    def connect(self):
        reader = Reader(self.context, self.port)
        reader.conn.connect()
        need(reader.conn.sock.version() == "TLSv1.3")
        self.readers.append(reader)
        return reader

    def finish(self):
        for reader in self.readers:
            reader.conn.close()
        self.readers.clear()
        need(self.service.drain())
        counts = self.service.stats()
        need(not any(counts[k] for k in ("bad", "errors", "open", "offline")))
        return {
            k: counts[k]
            for k in ("rx", "tx", "bytes", "connections", "check", "revision")
        }


@contextmanager
def origin(ctx):
    with lab._Server((HOST, 0), Handler) as server:
        port = server.server_address[1]
        service = lab._Service("lab", port, None, ctx.server, None, None)
        server.service = service
        obj = Origin(ctx.client, port, service)
        worker = threading.Thread(
            target=server.serve_forever, args=(0.02,), daemon=True
        )
        worker.start()
        try:
            yield obj
        finally:
            for reader in obj.readers:
                reader.conn.close()
            service.online(False)
            server.shutdown()
            worker.join(timeout=2)
            need(not worker.is_alive())


@contextmanager
def tls():
    with meter.contexts() as ctx:
        ctx.server.minimum_version = ssl.TLSVersion.TLSv1_3
        yield ctx
