"""Pass sealed lab bytes across a private socket pair. No listener, DNS or remote host."""

import hashlib
import socket
from http.client import HTTPConnection

from .lantern_chime_run import need

MIME = {"product": "text/html", "html": "text/html", "json": "application/json"}


def frames(kind, body, path):
    need(
        path.startswith("/") and path.isascii() and all(32 < ord(c) < 127 for c in path)
    )
    mime = MIME[kind]
    request = (
        f"GET {path} HTTP/1.1\r\nHost: shop.invalid\r\nAccept-Encoding: identity\r\n\r\n"
    ).encode()
    header = (
        f"HTTP/1.1 200 OK\r\nContent-Type: {mime}; charset=utf-8\r\n"
        f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n"
    ).encode()
    return request, header


def receipt(kind, body, path):
    request, header = frames(kind, body, path)
    return {
        "kind": kind,
        "request": len(request),
        "headers": len(header),
        "bytes": len(body),
        "digest": hashlib.sha256(body).hexdigest(),
    }


def fetch(kind, body, path):
    need(0 < len(body) < 65536)
    req, hdr = frames(kind, body, path)
    client, server = socket.socketpair()
    with client, server:
        client.settimeout(2)
        server.settimeout(2)
        conn = HTTPConnection("shop.invalid")
        conn.auto_open = False
        conn.sock = client
        conn.request("GET", path)
        need(server.recv(len(req), socket.MSG_WAITALL) == req)
        server.sendall(hdr + body)
        server.shutdown(socket.SHUT_WR)
        with conn.getresponse() as response:
            need(
                response.status == 200
                and response.getheader("Content-Type") == MIME[kind] + "; charset=utf-8"
            )
            content = response.read(65536)
            need(content == body)
        conn.close()
    return content, receipt(kind, content, path)
