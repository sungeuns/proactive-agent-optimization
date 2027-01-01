"""A laboratory-only PHP quote backend and paired counters for the q1 meter."""

import http.client
import socket
from contextlib import contextmanager
from pathlib import Path

from . import catch_renew_quote_wire as wire

cart, need = wire.cart, wire.need
PHP = Path(__file__).with_name("catch_renew_native.php")
TELEMETRY = r"""
$ow_writes = 0;
$ow_sessions = [0, 0];
$ow_statuses = [];
add_filter('query', static function($q) use (&$ow_writes, &$ow_sessions) {
    if (preg_match('/^\s*(INSERT|UPDATE|REPLACE|DELETE)\b/i', $q, $match)) {
        ++$ow_writes;
        if (stripos($q, 'ow_woocommerce_sessions') !== false)
            ++$ow_sessions[strtoupper($match[1]) === 'DELETE' ? 1 : 0];
    }
    return $q;
}, PHP_INT_MAX);
add_filter('rest_request_after_callbacks', static function($res, $handler, $request) use (&$ow_statuses, $dir) {
    $ow_statuses[] = is_wp_error($res) ? 0 : $res->get_status();
    if ($request->get_route() === '/wc/store/v1/cart' && !is_wp_error($res)) {
        $token = $res->get_headers()['Cart-Token'] ?? '';
        if ($token !== '') file_put_contents("$dir/guests",hash('sha256',$token)."\n",FILE_APPEND);
    }
    return $res;
}, 501, 3);
"""
EXTRA = r"""
    $row[]=(int)$wpdb->get_var("SELECT COALESCE(SUM(OCTET_LENGTH(session_value)),0) FROM {$wpdb->prefix}woocommerce_sessions");
    $row[]=$GLOBALS['ow_writes'];
    $row[]=$GLOBALS['ow_statuses'];
    $row[]=$GLOBALS['ow_sessions'];
"""


@contextmanager
def store(native=True):
    """Instrument only the temporary router before its first HTTP request."""
    need(Path.cwd() == Path("/lab") and [x for _, x in socket.if_nameindex()] == ["lo"])
    with cart.store() as fixture:
        dest = fixture[-1].parent
        need(dest.parent == Path("/tmp") and dest.name.startswith("ow-wc-"))
        router = dest / "lab-router.php"
        src = router.read_text()

        def change(a, b):
            nonlocal src
            need(src.count(a) == 1)
            src = src.replace(a, b)

        marker = "$start = $wpdb->num_queries;"
        change(marker, marker + TELEMETRY)
        marker = 'file_put_contents("$dir/metrics"'
        change(marker, EXTRA + marker)
        if native:
            change("['cart','cart/update-customer','cart/add-item']", "['lab-quote']")
            (dest / "quote_route.php").write_bytes(PHP.read_bytes())
        router.write_text(src)
        yield fixture


class Verifier(wire.Verifier):
    """Reuse the TLS client, q1 grammar, and deadline validation without sending cookies."""

    def call_once(self, query):
        head = (
            f"POST /wp-json/wc/store/v1/lab-quote HTTP/1.1\r\n"
            f"Host: {wire.HOST}:{self.port}\r\nConnection: close\r\n"
            f"X-OW-Lab: {self.key}\r\nAccept-Encoding: identity\r\n"
            f"Content-Type: {wire.TYPE}\r\nContent-Length: {len(query)}\r\n\r\n"
        ).encode("ascii")
        with socket.create_connection((wire.HOST, self.port), timeout=15) as sock:
            sock.sendall(head + query)
            with sock.makefile("rb") as f:
                raw = f.read(cart.LIMIT)
        headers, sep, payload = raw.partition(b"\r\n\r\n")
        self.trace.append(
            [len(head), len(query), len(headers) + len(sep), len(payload)]
        )
        need(sep and len(raw) < cart.LIMIT)
        with http.client.HTTPResponse(cart.quote_http.Memory(raw)) as reply:
            reply.begin()
            need(
                payload == reply.read() and reply.getheader("Content-Type") == wire.TYPE
            )
            need(reply.getheader("Cache-Control") == "private, no-store")
            for field in (
                "Cart-Token",
                "Nonce",
                "Set-Cookie",
                "X-WP-Nonce",
                "Cart-Hash",
            ):
                need(reply.getheader(field) is None)
            need(
                reply.status == 200
                or (payload == wire.HOLD and reply.status in (400, 408, 502))
            )
            return reply.status, payload

    def quote(self, raw):
        self.trace = []
        try:
            _, nonce, deadline = wire.parse(raw)
            need(nonce not in self.used)
        except (ValueError, TypeError):
            return 400, wire.HOLD
        begin = wire.now()
        if not 0 < deadline - begin <= wire.FRESH:
            return 408, wire.HOLD
        self.used.add(nonce)
        try:
            status, body = self.call_once(raw)
            end = wire.now()
            if end >= deadline:
                return 408, wire.HOLD
            if status == 200:
                wire.validate(body, raw, begin, end)
            return status, body
        except (ValueError, TypeError, OSError, http.client.HTTPException):
            return 502, wire.HOLD
