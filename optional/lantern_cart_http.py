"""Closed loopback client. Only fresh local WP installations and generated carts."""

import gzip
import json
import re
import secrets
import shutil
import time
from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from .woo.basket_store import insert
from .woo.quote_http import quote_router
from .woo.quote_ucp import VERSION, lab, require

HERE = Path(__file__).parent
PATH = "/wc/ucp/v1/carts"
UCP = ("retry", "get", "put", "post")


def router(dest, source):
    require(
        dest.parent == Path("/tmp") and dest.name.startswith("ow-wc-"), "Local only"
    )
    plugins = dest / "wordpress/wp-content/mu-plugins"
    plugins.mkdir(mode=0o700, exist_ok=True)
    shutil.copyfile(HERE / "lantern_cart.php", plugins / "cart-stage.php")
    result = quote_router(dest, source)
    src = result.read_text()
    src = insert(
        src,
        "if (PHP_SAPI !== 'cli-server'",
        r"""
$ucp=str_starts_with($uri,'/wp-json/wc/ucp/v1/');
if ($ucp) {
    $prefix='/wp-json/wc/ucp/v1/';
    $path=substr($uri,strlen($prefix));
    $allowed=[];
    if ($uri===$_SERVER['REQUEST_URI'] && !isset($_SERVER['HTTP_COOKIE'])
        && !isset($_SERVER['HTTP_CART_TOKEN']) && !isset($_SERVER['HTTP_AUTHORIZATION'])
        && (($_SERVER['REQUEST_METHOD']==='POST' && $path==='carts')
        || (in_array($_SERVER['REQUEST_METHOD'],['GET','PUT'],true)
        && preg_match('~^carts/[A-Za-z0-9_.-]{10,2048}$~D',$path)))) $allowed=[$path];
} elseif (!in_array($path,['cart','batch'],true)) $allowed=[];
""",
    )
    src = insert(
        src,
        "$calls = 0;",
        r"""
if (!\Automattic\WooCommerce\StoreApi\Utilities\Ucp\Utils::is_enabled())
    throw new RuntimeException('Missing native UCP');
function ow_cart_counts() {
    global $wpdb;
    return [(int)$wpdb->get_var("SELECT COUNT(*) FROM {$wpdb->prefix}woocommerce_sessions"),
        (int)$wpdb->get_var("SELECT COUNT(*) FROM {$wpdb->prefix}wc_ucp_idempotency_keys")];
}
$prior=ow_cart_counts();
register_shutdown_function(static function () use ($dir,$prior) {
    file_put_contents("$dir/cart-counts",json_encode([$prior,ow_cart_counts()])."\n",FILE_APPEND);
});
""",
    )
    src = src.replace("'/wc/store/v1/'.$path;", "substr($prefix,8).$path;")
    require("substr($prefix,8)" in src, "Unchanged route")
    result.write_text(src)
    return result


@contextmanager
def local():
    with (
        patch("optional.woo.quote_http.quote_router", router),
        lab.fixture(quote_lab=True) as (ask, pid, port, key, metrics),
    ):
        versions = ask("versions", stage="init")
        ask("update", id=pid, price=104200)
        for country in lab.ZONES:
            ask("zones", op="set", country=country, before_coupon=country == "KR")
        yield ask, versions, Traffic(pid, port, key, metrics)


class Traffic:
    def __init__(self, pid, port, key, metrics):
        self.pid, self.port, self.key, self.metrics = pid, port, key, metrics
        self.count = 0
        self.carts = {}
        self.first = secrets.token_hex(16)

    def send(self, method, path, headers, body=None):
        # A request uses a fresh TCP connection. Construct and count the wire
        # headers explicitly including the private fixture access header.
        conn = HTTPConnection("127.0.0.1", self.port, timeout=12)
        payload = (
            json.dumps(body, separators=(",", ":")).encode()
            if body is not None
            else b""
        )
        fields = {
            "Host": f"127.0.0.1:{self.port}",
            "Content-Type": "application/json",
            "Accept-Encoding": "gzip",
            "Connection": "close",
            "X-OW-Lab": self.key,
            **headers,
        }
        if payload:
            fields["Content-Length"] = str(len(payload))
        url = "/wp-json" + path
        origin = time.monotonic_ns()
        try:
            conn.putrequest(method, url, skip_host=True, skip_accept_encoding=True)
            for name, value in fields.items():
                conn.putheader(name, value)
            conn.endheaders(payload)
            with conn.getresponse() as reply:
                heads = reply.getheaders()
                code = reply.status
                require(
                    code in (200, 201, 207)
                    and reply.version == 11
                    and not reply.chunked,
                    f"Unexpected HTTP response {code}",
                )
                require(reply.getheader("Content-Encoding") == "gzip", "Expected gzip")
                buf = reply.read(2**20)
                elapsed = (time.monotonic_ns() - origin) // 1000
                require(len(buf) < 2**20, "Oversize body")
                replay = reply.getheader("Idempotency-Replayed")
                require(replay in (None, "true"), "Unexpected replay header")
                tokens = {k: reply.getheader(k) for k in ("Cart-Token", "Nonce")}
                response = json.loads(gzip.decompress(buf))
                status_line = f"HTTP/1.1 {code} {reply.reason}"
        finally:
            conn.close()
        self.count += 1
        other = self.metrics.with_name("cart-counts")
        for _ in range(150):
            if self.metrics.exists() and other.exists():
                a, b = (f.read_text().splitlines() for f in (self.metrics, other))
                if len(a) == len(b) == self.count:
                    break
            time.sleep(0.002)
        else:
            raise RuntimeError("Incomplete HTTP measurements")
        calls, _start, _sql, cpu, sessions = json.loads(a[-1])
        prior, end = json.loads(b[-1])
        require(sessions == end[0], "Session counters")

        def size(line, entries):
            return len(line) + 4 + sum(len(k) + len(v) + 4 for k, v in entries)

        wire = (
            size(f"{method} {url} HTTP/1.1", fields.items())
            + len(payload)
            + size(status_line, heads)
            + len(buf)
        )
        return (
            response,
            tokens,
            {
                "http": code,
                "wire": wire,
                "us": elapsed,
                "cpu": cpu,
                "calls": calls,
                "sessions": end[0] - prior[0],
                "keys": end[1] - prior[1],
                "replayed": replay is not None,
            },
        )

    def native(self, mode):
        require(mode in UCP, "Unknown arm")
        saved = self.carts.get(mode)
        verb = mode.upper() if saved and mode in ("get", "put") else "POST"
        path = PATH if verb == "POST" else PATH + "/" + saved
        headers = {"UCP-Agent": f'version="{VERSION}"'}
        body = None
        if verb != "GET":
            headers["Idempotency-Key"] = (
                self.first if mode == "retry" else secrets.token_hex(16)
            )
            body = {
                "line_items": [{"item": {"id": str(self.pid)}, "quantity": 1}],
                "discounts": {"codes": ["save10"]},
            }
        data, _, cost = self.send(verb, path, headers, body)
        require(data["ucp"]["version"] == VERSION, "UCP version")
        if data["ucp"]["status"] == "success":
            token = data["id"]
            require(re.fullmatch("[a-zA-Z0-9_.-]{10,2048}", token), "Cart ID shape")
            if mode != "post":
                require(
                    self.carts.setdefault(mode, token) == token
                    and len(set(self.carts.values())) == len(self.carts),
                    "Cart overlap",
                )
            else:
                require(token not in self.carts.values(), "Reused control")
        return data, cost

    def fresh(self, zone):
        cart, tokens, init = self.send("GET", lab.PREFIX + "cart", {})
        require(
            all(tokens.values()) and not cart["items"] and not cart["coupons"],
            "Expected fresh guest",
        )
        addr = lab.address(zone)
        bodies = [
            {"shipping_address": addr, "billing_address": addr},
            {"id": self.pid, "quantity": 1},
            {"code": "save10"},
        ]
        req = [
            {
                "method": "POST",
                "path": lab.PREFIX + p,
                "headers": {"Nonce": tokens["Nonce"]},
                "body": v,
            }
            for p, v in zip(lab.PATHS, bodies, strict=True)
        ]
        result, _, cost = self.send(
            "POST",
            lab.PREFIX + "batch",
            tokens,
            {"requests": req, "validation": "normal"},
        )
        first, add, apply = result["responses"]
        status = [v["status"] for v in (first, add, apply)]
        require(
            status[0] == 200
            and status[1] in (200, 201, 400, 409)
            and status[2] in (200, 400, 409),
            f"Unexpected batch status {status}",
        )
        return (
            (apply["body"] if status[1] < 300 and status[2] == 200 else None),
            status,
            [init, cost],
        )
