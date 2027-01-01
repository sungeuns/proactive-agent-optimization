"""HTTP/1.1 wire accounting for a private WordPress lab, no remote endpoint input."""

import gzip
import json
import secrets
import shutil
import socket
import time
from http.client import HTTPResponse
from io import BytesIO

from . import turns_batch as lab
from .basket_store import insert
from .prices import require


def quote_router(dest, source):
    """Only extend the CLI fixture under its original method, key and IP checks."""
    src = source.read_text()
    changes = {
        "...$writes,'batch'": "...$writes,'batch','lab-quote','lab-full','lab-keep'",
        'file_put_contents("$dir/metrics"': """$row[]=(int)$wpdb->get_var("SELECT COUNT(*) FROM {$wpdb->prefix}woocommerce_sessions");
    file_put_contents("$dir/metrics" """.rstrip(),
    }
    for marker, value in changes.items():
        require(src.count(marker) == 1, "Router changed")
        src = src.replace(marker, value)
    src = insert(
        src,
        "$before=ow_elapsed_cpu();",
        r"""
if (($_SERVER['HTTP_ACCEPT_ENCODING']??'')==='gzip') {
    ob_start(static function($body){
        if ($body==='') return '';
        header('Content-Encoding: gzip');
        header('Vary: Accept-Encoding',false);
        header_remove('Content-Length');
        return gzencode($body,6);
    });
}
""",
    )
    src = insert(
        src,
        "$GLOBALS['wp']->query_vars",
        r"""
if (in_array($path,['lab-quote','lab-full','lab-keep'],true)) require __DIR__.'/quote_route.php';
""",
    )
    router = dest / "lab-router.php"
    router.write_text(src)
    shutil.copyfile(source.with_name("quote_route.php"), dest / "quote_route.php")
    return router


class Memory:
    def __init__(self, raw):
        self.raw = raw

    def makefile(self, *args):
        return BytesIO(self.raw)


class Guest(lab.Guest):
    def __init__(
        self, port, key, pid, metrics, counts, compressed=False, project=False
    ):
        super().__init__(port, key, pid, metrics, counts)
        self.headers["Accept-Encoding"] = "gzip" if compressed else "identity"
        self.project = project
        self.compressed = compressed

    def call(self, route, body=None):
        verb = "GET" if body is None else "POST"
        raw = (
            json.dumps(body, separators=(",", ":")).encode()
            if body is not None
            else b""
        )
        url = "/wp-json" + self.path(route)
        require(
            route
            in (
                *lab.PATHS,
                "batch",
                "cart",
                "lab-quote",
                "lab-full",
                "lab-keep",
                f"products/{self.pid}",
            ),
            "Unknown lab route",
        )
        headers = {
            "Host": f"127.0.0.1:{self.port}",
            "Connection": "close",
            **self.headers,
        }
        if body is not None:
            headers["Content-Length"] = str(len(raw))
        require(
            all("\r" not in v and "\n" not in v for v in (url, *headers.values())),
            "Invalid lab header",
        )
        head = (
            f"{verb} {url} HTTP/1.1\r\n"
            + "".join(f"{k}: {v}\r\n" for k, v in headers.items())
            + "\r\n"
        ).encode("ascii")
        t = time.perf_counter_ns()
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as conn:
            conn.sendall(head + raw)
            with conn.makefile("rb") as stream:
                blob = stream.read(1024**2)
        elapsed = (time.perf_counter_ns() - t) // 1000
        h, sep, payload = blob.partition(b"\r\n\r\n")
        require(
            sep and len(blob) < 1024**2 and h.startswith(b"HTTP/1.1 "),
            "Missing HTTP boundary",
        )
        with HTTPResponse(Memory(blob)) as reply:
            reply.begin()
            status = reply.status
            buf = reply.read()
            require(buf == payload, "Unexpected HTTP transfer coding")
            require(
                status in (200, 201, 207, 400),
                f"Unexpected {route} HTTP status {status}",
            )
            if route.startswith("lab-"):
                require(
                    not any(
                        reply.getheader(k)
                        for k in ("Nonce", "Cart-Token", "Set-Cookie")
                    ),
                    "Private headers exposed",
                )
                if status == 200:
                    require(
                        "no-store" in reply.getheader("Cache-Control", ""),
                        "Missing privacy directive",
                    )
            if status == 200 or buf:
                require(
                    (reply.getheader("Content-Encoding") == "gzip") == self.compressed,
                    "Wrong compression",
                )
            data = gzip.decompress(buf) if self.compressed else buf
            decoded = json.loads(data) if data else {}
            for k in ("Nonce", "Cart-Token"):
                v = reply.getheader(k)
                if v:
                    self.headers[k] = v
        if route == "cart":
            require(
                all(self.headers.get(k) for k in ("Nonce", "Cart-Token")),
                "Need separate guest",
            )
        self.counts[0] += 1
        for _ in range(150):
            lines = (
                self.metrics.read_text().splitlines() if self.metrics.exists() else []
            )
            if len(lines) == self.counts[0]:
                break
            time.sleep(0.002)
        else:
            raise RuntimeError("Metrics missing")
        callbacks, start, sql, cpu, sessions = json.loads(lines[-1])
        self.trace.append(
            {
                "route": "product" if route.startswith("products/") else route,
                "status": status,
                "send_head": len(head),
                "send_body": len(raw),
                "get_head": len(h) + 4,
                "get_body": len(buf),
                "expanded": len(data),
                "elapsed_us": elapsed,
                "callbacks": callbacks,
                "startup_sql": start,
                "sql": sql,
                "cpu_us": cpu,
                "sessions": sessions,
            }
        )
        return status, decoded

    def preview(self, route, zone, coupon):
        request = {
            "sku": "UTC",
            "zone": zone,
            "coupon": coupon,
            "ref": secrets.token_hex(12),
        }
        start = int(time.time())
        status, reply = self.call("lab-" + route, request)
        require(
            status == 200
            and reply.pop("ref") == request["ref"]
            and start <= reply.pop("observed") <= int(time.time()),
            "Unbound or stale answer",
        )
        if reply.get("status") != "ready":
            require(
                reply in ({"status": "unavailable"}, {"status": "coupon_rejected"}),
                "Unexpected denial",
            )
            return reply
        price = reply.pop("price")
        if route == "full":
            reply = lab.require_cart(reply["cart"], self.pid, zone, coupon)
        require(
            reply["total"]
            == price - reply["discount"] + reply["tax"] + reply["shipping"],
            "Quote mismatch",
        )
        return reply
