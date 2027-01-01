"""A private test HTTPS origin. No host network, proxies or credentials."""

import html
import json
import os
import socket
import ssl
import subprocess
import time
import xml.etree.ElementTree as tree
from contextlib import contextmanager
from http.client import HTTPSConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from tools import offerwatch_renew_bulletin as api

from . import catch_renew_bulletin_native_live as lab

HOST = "shop.invalid"
SITE = "https://" + HOST
CERT = "/tmp/merchant.pem"
KEY = "/tmp/merchant.key"
HTML = "/offers.html"
TIMED = "/preview.html"
FIXED = "/current"
LANES = ("plain", "timed", "current", "bulletin")
PATHS = dict(zip(LANES, [HTML, TIMED, FIXED, api.BULLETIN]))


def ms():
    return time.time_ns() // 1000000


def render(data):
    result = [
        '<html lang="ko"><head><title>매장 공개 상품</title></head><body>',
        f'<time id="now">{data["at"]}</time>',
    ]
    if data["next"] is not None:
        result.append(f'<time id="next">{data["next"]}</time>')
    result.append(
        "<table><thead><tr><th>ID</th><th>SKU</th><th>정가</th><th>판매가</th><th>배송비</th><th>재고</th><th>할인가</th><th>시작</th><th>종료</th></tr></thead><tbody>"
    )
    for product in data["items"]:
        result.append(
            "<tr>"
            + "".join(
                "<td>"
                + html.escape(
                    ""
                    if x is None
                    else ("있음" if x else "없음")
                    if type(x) is bool
                    else str(x)
                )
                + "</td>"
                for x in product
            )
            + "</tr>"
        )
    return ("".join(result) + "</tbody></table></body></html>").encode()


def unpack(blob):
    doc = tree.fromstring(blob)
    nxt = doc.findtext("./body/time[@id='next']")
    rows = []
    for tr in doc.findall("./body/table/tbody/tr"):
        row = [cell.text for cell in tr.findall("td")]
        assert len(row) == 9 and row[5] in ("있음", "없음")
        rows.append(
            [
                x if i == 1 else x == "있음" if i == 5 else int(x) if x else None
                for i, x in enumerate(row)
            ]
        )
    data = {
        "v": 1,
        "at": int(doc.findtext("./body/time[@id='now']")),
        "items": rows,
        "more": False,
        "next": int(nxt) if nxt else None,
    }
    return api.parse(json.dumps(data).encode(), api.CATALOG)


def private():
    return (
        Path.cwd() == Path("/lab")
        and socket.if_nameindex() == [(1, "lo")]
        and os.environ["HOME"].startswith("/tmp")
    )


def route(port):
    # Isolated test DNS mapping only. Still require certificate chain and server name.
    assert private()

    def dial(address, timeout, source_address):
        assert address == (HOST, 443) and source_address is None
        return socket.create_connection(("127.0.0.1", port), timeout)

    return dial


def control(path, port):
    assert path in (HTML, TIMED, FIXED)
    conn = HTTPSConnection(
        HOST, timeout=5, context=ssl.create_default_context(cafile=CERT)
    )
    conn._create_connection = route(port)
    try:
        conn.request("GET", path)
        res = conn.getresponse()
        assert res.status == 200
        raw = res.read(256 * 1024)
        assert len(raw) < 256 * 1024
        return unpack(raw) if path != FIXED else api.parse(raw, api.BULLETIN)
    finally:
        conn.close()


@contextmanager
def bridge(port, key):
    assert private()
    subprocess.run(
        [
            "/usr/bin/openssl",
            "req",
            "-new",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:prime256v1",
            "-nodes",
            "-x509",
            "-days",
            "1",
            "-subj",
            "/CN=" + HOST,
            "-addext",
            "subjectAltName=DNS:" + HOST,
            "-keyout",
            KEY,
            "-out",
            CERT,
        ],
        check=True,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=5,
    )
    entries = []

    class Server(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            assert self.path in (*PATHS.values(), api.CATALOG)
            assert self.headers["Host"] == HOST
            assert not any(
                k in self.headers
                for k in ("Cookie", "Authorization", "Cart-Token", "Nonce")
            )
            assert self.headers.get("Content-Length", "0") == "0"
            src = lab.BULLETIN if self.path in (FIXED, api.BULLETIN) else lab.CATALOG
            begin = ms()
            status, _, sensitive, obj = lab.request(port, key, src)
            assert status == 200 and sensitive == 0
            if self.path in (HTML, FIXED):
                obj["next"] = None
            table = self.path in (HTML, TIMED)
            blob = (
                render(obj)
                if table
                else json.dumps(obj, separators=(",", ":")).encode()
            )
            entries.append(
                [
                    self.path,
                    begin,
                    ms(),
                    len(blob),
                    obj["at"],
                    obj["next"],
                    obj["more"],
                    len(obj["items"]),
                ]
            )
            self.send_response(200)
            self.send_header("Content-Length", str(len(blob)))
            self.send_header(
                "Content-Type", "text/html" if table else "application/json"
            )
            self.send_header("Cache-Control", "private, no-store, max-age=0")
            self.end_headers()
            self.wfile.write(blob)

    with ThreadingHTTPServer(("127.0.0.1", 0), Server) as httpd:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(CERT, KEY)
        httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
        thread = Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            local = httpd.server_address[1]
            with (
                socket.create_connection(("127.0.0.1", local), 3) as sock,
                ssl.create_default_context(cafile=CERT).wrap_socket(
                    sock, server_hostname=HOST
                ) as session,
            ):
                version = session.version()
            try:
                with socket.create_connection(("127.0.0.1", local), 3) as sock:
                    ssl.create_default_context(cafile=CERT).wrap_socket(
                        sock, server_hostname="other.invalid"
                    )
            except ssl.SSLCertVerificationError:
                mismatch = True
            else:
                raise ValueError("hostname not verified")
            yield local, entries, {"version": version, "mismatchRejected": mismatch}
        finally:
            httpd.shutdown()
            thread.join(timeout=4)
