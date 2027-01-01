"""Route tagged cart reads to real WooCommerce, on the disposable store only."""

import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from tools import sprint
from tools.sale_times import require

from . import bell_live as b
from . import sprint_woo as w

c = b.c


@contextmanager
def store():
    native = b.native
    original = native.shop
    tag = threading.local()
    role = "if ($role==='sprint_woo' && isset($input['challenge'])) {require __DIR__.'/../sprint_guard.php';exit(1);}\n"

    @contextmanager
    def capture():
        with original() as group:

            def ask(name, **kwargs):
                if name == "sprint_woo" and getattr(tag, "value", None) is not None:
                    raw = group[0](name, challenge=tag.value, **kwargs)
                    tag.result = raw[3:]
                    return raw[:3]
                return group[0](name, **kwargs)

            yield (ask, *group[1:])

    with (
        patch.object(native, "shop", capture),
        patch.object(w, "ROLE", role + w.ROLE),
        patch.object(b.base, "woo", w),
        b.store() as call,
    ):

        def shop(cmd, challenge=None):
            if challenge is None:
                return call(cmd)
            tag.value = challenge
            tag.result = None
            try:
                result = call(cmd)
                require(tag.result is not None)
                return (*result, *tag.result)
            finally:
                tag.value = None
                tag.result = None

        yield shop


@contextmanager
def server(folder, shop):
    ctx, _ = b.lab.tls(folder)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            require(
                self.headers["Host"] == "offerwatch.invalid"
                and self.path.startswith(w.CART)
            )
            require(
                not any(
                    k in self.headers
                    for k in ("Cookie", "Authorization", "Referer", "Origin")
                )
            )
            size = int(self.headers.get("Content-Length", "0"))
            require(0 <= size < 1024)
            body = json.loads(self.rfile.read(size)) if size else None
            cmd = "rest", self.command, self.path, self.headers.get("Cart-Token"), body
            nonce = self.headers.get("X-OfferWatch-Check")
            if nonce is None:
                code, key, data = shop(cmd)
                echo = None
            else:
                code, key, data, echo, n = shop(cmd, nonce)
                if echo:
                    require(n > 0 and echo == nonce)
            raw = c.compact(data)
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            if key:
                self.send_header("Cart-Token", key)
            if echo:
                self.send_header("X-OfferWatch-Rates", echo)
            self.end_headers()
            self.wfile.write(raw)

        do_POST = do_GET

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as site:
        site.socket = ctx.wrap_socket(site.socket, server_side=True)
        thread = threading.Thread(target=site.serve_forever, daemon=True)
        thread.start()
        try:
            yield [str(site.server_port), str(folder / "cert.pem")]
        finally:
            site.shutdown()
            thread.join(5)


def baseline(shop):
    last = None

    def ask(path, k=None, d=None):
        nonlocal last
        code, last, reply = shop(("rest", "POST" if d else "GET", path, k, d))
        require(code in (200, 201))
        return c.compact(reply), last

    values = c.fresh(ask, w.POLICY, lambda: None)
    return values, last


def change(shop):
    for action in ("before", "sale", "shipping", "packing:on"):
        shop(action)
    initial, key = baseline(shop)
    shop("packing:off")
    published, _ = baseline(shop)
    shop(("seller", "dearer"))
    actual, _ = baseline(shop)
    out = []
    for challenge in (
        "",
        "malformed",
        sprint.secrets.token_hex(16),
        sprint.secrets.token_hex(16),
    ):
        status, key, data, echo, seen = shop(
            ("rest", "GET", w.CART, key, None), challenge
        )
        require(status == 200)
        raw = c.compact(data)
        values = c.decode_cart(data, w.POLICY["item"], "04524")
        try:
            allowed = (
                sprint.inspect_cart(raw, w.POLICY | {"shipping": 2500}) == published
            )
        except ValueError:
            allowed = False
        out.append(
            {
                "values": values,
                "observed": seen,
                "echo": echo == challenge,
                "matches_old": allowed,
            }
        )
    return {"initial": initial, "published": published, "actual": actual, "reads": out}


OUT = b.ROOT / "results" / "sprint-guard.json"


def verify(data):
    base = [97500, 2500, 2200, 102200]
    old = [97500, 2500, 0, 100000]
    current = [97500, 4000, 0, 101500]
    require(
        data
        == {
            "initial": base,
            "published": old,
            "actual": current,
            "reads": [
                {"values": old, "observed": 0, "echo": False, "matches_old": True},
                {"values": old, "observed": 0, "echo": False, "matches_old": True},
                {"values": current, "observed": 1, "echo": True, "matches_old": False},
                {"values": current, "observed": 1, "echo": True, "matches_old": False},
            ],
        }
    )
    return data


if __name__ == "__main__":
    import argparse

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        with store() as shop:
            result = verify(change(shop))
        OUT.write_bytes(c.compact(result) + b"\n")
    print(verify(json.loads(OUT.read_bytes())))
