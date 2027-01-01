"""One private anonymous GET of current terms for one synthetic KR product."""

import json
import secrets
import select
import tempfile
import threading
import time
from contextlib import ExitStack, contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tools import launch_kit
from tools.sale_times import require, unique

from . import beacon_store
from . import swift_store as lab

SOURCE = Path(__file__).with_suffix(".php")
PATH = "/wp-json/offerwatch-lab/v1/terms/11"
TERMS = ("terms", "terms2", "terms3")


def router():
    # Reuse the isolated WordPress bootstrap and metrics only.
    source = lab.ROUTER.read_text()
    before, after = source.split("$reads=")
    body = after[after.index("if (PHP_SAPI") :]
    guard, tail = body.split("$GLOBALS['wp_filter']['muplugins_loaded']")
    core = tail[tail.index("require ABSPATH.'wp-settings.php';") :].split(
        "if ($uri==='/html/11')"
    )[0]
    return (
        before
        + f"$reads=['{PATH}'];\n$writes=[];\n"
        + guard
        + core
        + "require __DIR__.'/beacon_terms.php';\n"
    )


def parse(raw):
    require(type(raw) is bytes and 0 < len(raw) <= 192)
    data = json.loads(raw.decode(), object_pairs_hook=unique)
    require(
        type(data) is dict
        and set(data) == {"unit", "shipping", "stock", "sale", "start", "end"}
    )
    require(all(type(data[k]) is bool for k in ("sale", "stock")))
    require(
        all(
            type(data[k]) is int and 0 <= data[k] < 10**10 for k in ("unit", "shipping")
        )
    )
    start, end = data["start"], data["end"]
    require(
        (not data["sale"] and start is None and end is None)
        or (type(start) is int and type(end) is int and 0 < start < end < 2**63)
    )
    return data


def read(server):
    require(server.lab)
    raw, token = lab.c.HTTPS(lab.c.LAB, server.lab)(PATH)
    require(token is None)
    return parse(raw), len(raw)


def allowed(method, path, headers):
    return (
        method == "GET"
        and path == PATH
        and headers.get_all("Host") == ["offerwatch.invalid"]
        and all(
            name.lower() in {"host", "accept", "accept-encoding", "cache-control"}
            for name in headers
        )
    )


@contextmanager
def lane(dest, env, folder, generated):
    folder.mkdir(mode=0o700)
    key = secrets.token_hex(32)
    tls, _ = lab.pin_live.tls(folder)
    state = SimpleNamespace(metrics=[], delay_ms=0)
    with ExitStack() as stack:
        with patch.object(lab, "ROUTER", generated):
            port, proc = stack.enter_context(lab.backend(dest, env, key))
        state.pid = proc.pid

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                if not allowed(self.command, self.path, self.headers):
                    return self.send_error(400)
                conn = HTTPConnection("127.0.0.1", port, timeout=5)
                try:
                    time.sleep(state.delay_ms / 1000)
                    conn.request(
                        "GET",
                        PATH,
                        headers={"Host": "offerwatch.invalid", "X-OW-Lab": key},
                    )
                    with conn.getresponse() as resp:
                        raw = resp.read(193)
                        require(select.select([proc.stdout], [], [], 3)[0])
                        state.metrics.append(
                            lab.measurement(proc.stdout.readline(), resp.status)
                        )
                        require(
                            resp.getheader("Set-Cookie") is None
                            and resp.getheader("Cart-Token") is None
                        )
                        if resp.status != 200:
                            return self.send_error(503)
                        parse(raw)
                        self.send_response(200)
                        self.send_header("Content-Length", str(len(raw)))
                        self.send_header("Content-Type", "application/json")
                        self.send_header("Cache-Control", "no-store")
                        self.end_headers()
                        self.wfile.write(raw)
                finally:
                    conn.close()

        site = stack.enter_context(HTTPServer(("127.0.0.1", 0), Handler))
        site.socket = tls.wrap_socket(site.socket, server_side=True)
        state.lab = (site.server_port, str(folder / "cert.pem"))
        thread = threading.Thread(target=site.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            read(state)
            read(state)
            state.metrics.clear()
            yield state
        finally:
            site.shutdown()
            thread.join(5)


@contextmanager
def store(cart, folder, lanes):
    require(len(lanes) == len(set(lanes)))
    names = tuple(dict.fromkeys(("terms", *(n for n in lanes if n in TERMS))))
    regular = tuple(n for n in lanes if n not in TERMS)
    params = []
    orig = lab.runtime.database

    @contextmanager
    def remember(dest, base, exe, env):
        with orig(dest, base, exe, env) as secret:
            params.append((dest, env | {"OW_LAB": str(dest), "OW_DB_PASS": secret}))
            yield secret

    with (
        patch.object(lab.runtime, "database", remember),
        beacon_store.store(cart, folder, regular) as shop,
        ExitStack() as stack,
    ):
        ((dest, env),) = params
        script = dest / "terms-router.php"
        script.write_text(router())
        (dest / SOURCE.name).write_bytes(SOURCE.read_bytes())
        for name in names:
            shop[4][name] = stack.enter_context(
                lane(dest, env, folder / ("terms-" + secrets.token_hex(6)), script)
            )
        yield shop


def smoke():
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        folder = Path(tmp)
        cart = folder / "cart.php"
        cart.write_bytes(launch_kit.cart_only())
        with store(cart, folder, ("cart", "html", *TERMS)) as (
            call,
            _,
            cmd,
            _,
            servers,
            peek,
        ):
            start = int(time.time()) - 1

            def sale():
                cmd("sale", start=start, end=start + 100, unit=97500)

            def check(label):
                before = peek()
                rows = [read(servers[name]) for name in TERMS]
                print(label, rows[0], flush=True)
                require(before == peek() and all(row == rows[0] for row in rows))
                return rows[0][0]

            sale()
            active = check("sale")
            require(
                active
                == {
                    "unit": 97500,
                    "shipping": 2500,
                    "stock": True,
                    "sale": True,
                    "start": start,
                    "end": start + 100,
                }
            )
            sale()
            require(check("same") == active)
            call(("seller", "dearer"))
            require(check("shipping") == active | {"shipping": 4000})
            call(("seller", "cheaper"))
            cmd("reset")
            require(
                check("reset")
                == {
                    "unit": 111000,
                    "shipping": 2500,
                    "stock": True,
                    "sale": False,
                    "start": None,
                    "end": None,
                }
            )
            sale()
            cmd("swift_stock")
            require(check("stock") == active | {"stock": False})


if __name__ == "__main__":
    smoke()
