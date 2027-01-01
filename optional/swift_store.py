"""One warm private Store API process and loopback TLS bridge per comparison lane."""

import argparse
import json
import re
import secrets
import select
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from contextlib import ExitStack, contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from statistics import median
from types import SimpleNamespace
from unittest.mock import patch

from tools import agenda, launch_kit, nativewatch, swift
from tools.sale_times import require

from . import agenda_live, pin_live, wire_store
from .woo import runtime

c = agenda.c
PRODUCT = c.API + "products/11"
HTML = "/html/11"
CART = c.API + "cart"
BATCH = c.API + "batch"
WRITES = (CART + "/update-customer", CART + "/add-item")
ADDRESS = {"country": "KR", "postcode": "04524", "state": "", "city": ""}
BODIES = (
    {"shipping_address": ADDRESS, "billing_address": ADDRESS},
    {"id": 11, "quantity": 1},
)
ROUTER = Path(__file__).with_name("swift_router.php")


def allowed(method, path, token, raw):
    if method == "GET":
        return path in (PRODUCT, HTML, CART) and token is None and not raw
    if (
        method != "POST"
        or type(token) is not str
        or not re.fullmatch(r"[A-Za-z0-9_.=-]{1,4096}", token)
    ):
        return False
    try:
        body = agenda.memory.parse(raw)
    except (ValueError, TypeError, RecursionError):
        return False

    def same(value, expected):
        # Key order is immaterial, but true and 1 are different JSON types.
        return json.dumps(value, sort_keys=True) == json.dumps(expected, sort_keys=True)

    if path in WRITES:
        return same(body, BODIES[WRITES.index(path)])
    if (
        path != BATCH
        or type(body) is not dict
        or set(body) - {"validation", "requests"}
    ):
        return False
    items = body.get("requests")
    if (
        body.get("validation", "normal") not in ("normal", "require-all-validate")
        or type(items) is not list
        or len(items) != 2
    ):
        return False
    for sub, p, expected in zip(items, WRITES, BODIES, strict=True):
        if (
            type(sub) is not dict
            or set(sub) - {"method", "path", "body", "headers"}
            or sub.get("method") != "POST"
            or sub.get("path") != p.removeprefix("/wp-json")
            or not same(sub.get("body"), expected)
            or sub.get("headers", {}) not in ({}, {"Cart-Token": token})
        ):
            return False
    return True


def measurement(raw, status):
    row = json.loads(raw)
    require(type(row) is dict and set(row) == {"status", "sql", "cpu_us", "callbacks"})
    require(
        all(type(v) is int and v >= 0 for v in row.values()) and row["status"] == status
    )
    return row


@contextmanager
def backend(dest, env, private):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    doc = dest / ("http-" + secrets.token_hex(6))
    doc.mkdir(mode=0o700)
    cmd = [
        *runtime.binaries()[-1],
        "-d",
        "memory_limit=512M",
        "-d",
        "opcache.enable_cli=1",
        "-d",
        "display_errors=stderr",
        "-d",
        "sendmail_path=/bin/false",
        "-d",
        "allow_url_fopen=0",
        "-d",
        "date.timezone=UTC",
        "-S",
        f"127.0.0.1:{port}",
        "-t",
        str(doc),
        str(ROUTER),
    ]
    with subprocess.Popen(
        cmd,
        cwd=doc,
        env=env | {"OW_LAB_KEY": private, "OW_SALT": secrets.token_hex(48)},
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as proc:
        try:
            for _ in range(100):
                require(proc.poll() is None)
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                        break
                except ConnectionRefusedError:
                    time.sleep(0.025)
            else:
                raise RuntimeError("Private worker did not start")
            yield port, proc
        finally:
            proc.terminate()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()


@contextmanager
def lane(dest, env, folder):
    private = secrets.token_hex(32)
    folder.mkdir(mode=0o700)
    tls, _ = pin_live.tls(folder)
    state = SimpleNamespace(metrics=[], delay_ms=0)
    with backend(dest, env, private) as (port, proc):

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                token = self.headers.get("Cart-Token")
                try:
                    size = int(self.headers.get("Content-Length", 0))
                    require(
                        all(
                            len(self.headers.get_all(k, [])) <= 1
                            for k in ("Content-Length", "Cart-Token", "Host")
                        )
                    )
                    require(
                        self.headers["Host"] == "offerwatch.invalid"
                        and 0 <= size <= 16384
                    )
                    require(
                        not any(
                            k in self.headers
                            for k in (
                                "Nonce",
                                "Cookie",
                                "Authorization",
                                "Transfer-Encoding",
                            )
                        )
                    )
                    raw = self.rfile.read(size)
                    require(allowed(self.command, self.path, token, raw))
                except (ValueError, KeyError, TypeError, RecursionError):
                    return self.send_error(400)
                headers = {"X-OW-Lab": private, "Host": "offerwatch.invalid"}
                if token:
                    headers.update(
                        {"Cart-Token": token, "Content-Type": "application/json"}
                    )
                conn = HTTPConnection("127.0.0.1", port, timeout=8)
                try:
                    time.sleep(state.delay_ms / 1000)
                    conn.request(self.command, self.path, raw or None, headers)
                    with conn.getresponse() as resp:
                        data = resp.read(c.LIMIT + 1)
                        require(len(data) <= c.LIMIT)
                        require(select.select([proc.stdout], [], [], 3)[0])
                        state.metrics.append(
                            measurement(proc.stdout.readline(), resp.status)
                        )
                        self.send_response(resp.status)
                        self.send_header("Content-Length", str(len(data)))
                        self.send_header("Content-Type", resp.getheader("Content-Type"))
                        if resp.getheader("Cart-Token"):
                            self.send_header("Cart-Token", resp.getheader("Cart-Token"))
                        self.end_headers()
                        self.wfile.write(data)
                finally:
                    conn.close()

            do_POST = do_GET

        with HTTPServer(("127.0.0.1", 0), Handler) as site:
            site.socket = tls.wrap_socket(site.socket, server_side=True)
            state.lab = (site.server_port, str(folder / "cert.pem"))
            state.pid = proc.pid
            thread = threading.Thread(
                target=site.serve_forever, args=(0.05,), daemon=True
            )
            thread.start()
            try:
                fetch = c.HTTPS(c.LAB, state.lab)
                for _ in range(2):
                    fetch(PRODUCT)
                    fetch(HTML, html=True)
                fetch(CART)
                state.metrics.clear()
                yield state
            finally:
                site.shutdown()
                thread.join(5)


@contextmanager
def store(cart, folder, lanes):
    original = runtime.database
    params = []

    @contextmanager
    def remember(dest, base, exe, env):
        with original(dest, base, exe, env) as secret:
            params.append((dest, env | {"OW_LAB": str(dest), "OW_DB_PASS": secret}))
            yield secret

    require(len(set(lanes)) == len(lanes) > 0)
    with (
        patch.object(runtime, "database", remember),
        wire_store.store(cart) as resources,
        ExitStack() as stack,
    ):
        ((dest, env),) = params
        shutil.copyfile(cart, dest / "swift-cart.php")
        servers = {
            m: stack.enter_context(
                lane(dest, env, folder / ("swift-" + secrets.token_hex(6)))
            )
            for m in lanes
        }
        yield (*resources, servers)


def smoke():
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        folder = Path(tmp)
        cart = folder / "cart.php"
        cart.write_bytes(launch_kit.cart_only())
        lanes = ("serial", "batch")
        with store(cart, folder, lanes) as (_call, _read, cmd, _key, servers):
            starts = int(time.time()) + 3
            p = {
                "origin": c.LAB,
                "item": [11, "LEAD-B", 100000],
                "shipping": 2500,
                "budget": 1,
                "reads": 2,
                "interval": 1,
                "cadence": 4,
                "until": starts + 60,
            }
            for mode, agent in zip(lanes, (nativewatch, swift), strict=True):
                agent.begin(folder / mode, p)
                result = agent.tick(
                    folder / mode,
                    lambda origin, m=mode: c.HTTPS(origin, servers[m].lab),
                )
                require(result["state"] == "regular")
            time.sleep(max(0, starts + 0.05 - time.time()))
            cmd("sale", start=starts, end=starts + 50, unit=97500)
            time.sleep(max(0, result["next"] / 1000 - time.time() + 0.05))
            for mode, agent in zip(lanes, (nativewatch, swift), strict=True):
                server = servers[mode]
                try:
                    r = agent.tick(
                        folder / mode,
                        lambda origin, srv=server: c.HTTPS(origin, srv.lab),
                    )
                    print(mode, r["state"], len(r["alerts"]), flush=True)
                    require(len(r["alerts"]) == 1 and r["alerts"][0]["total"] == 100000)
                finally:
                    print(server.metrics, flush=True)


def benchmark(read, server, count=8):
    """Paired wall times for a fresh CLI page vs two warmed public reads."""
    require(type(count) is int and count > 1)
    web_us, cli_us = [], []
    fetch = c.HTTPS(c.LAB, server.lab)
    read()  # Warm CLI bytecode cache. The PHP server was warmed by lane().
    for i in range(count):
        for kind in ("cli", "web") if i % 2 == 0 else ("web", "cli"):
            start = time.perf_counter_ns()
            if kind == "cli":
                page = read()
                cli_us.append((time.perf_counter_ns() - start) // 1000)
            else:
                api = json.loads(fetch(PRODUCT)[0])
                price = agenda_live.price_block(fetch(HTML, html=True)[0].decode())
                web_us.append((time.perf_counter_ns() - start) // 1000)
        require(page["sku"] == api["sku"] == "LEAD-B")
        require(page["unit"] == price["unit"] == int(api["prices"]["price"]))
        require(page["sale"] == price["sale"] == api["on_sale"])
    # RSS is sampled separately from timing. Capture only GNU time's numeric result.
    original = subprocess.run
    rss = []

    def timed(args, **kw):
        require(args[-1] == "next_store" and "stderr" not in kw)
        output = original(
            ["/usr/bin/time", "-f", "%M", *args], stderr=subprocess.PIPE, **kw
        )
        rss.append(int(output.stderr.splitlines()[-1]))
        return output

    with patch.object(subprocess, "run", timed):
        read()
    (cli_peak,) = rss
    status = Path(f"/proc/{server.pid}/status").read_text()
    warm_peak = int(re.search(r"^VmHWM:\s+(\d+) kB$", status, re.MULTILINE)[1])
    return {
        "pairs": count,
        "cli_median_us": median(cli_us),
        "web_median_us": median(web_us),
        "cli_peak_kib": cli_peak,
        "web_peak_kib": warm_peak,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    options = parser.add_mutually_exclusive_group(required=True)
    options.add_argument("--smoke", action="store_true")
    options.add_argument("--benchmark", action="store_true")
    if parser.parse_args().smoke:
        smoke()
    else:
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            folder = Path(tmp)
            cart = folder / "cart.php"
            cart.write_bytes(launch_kit.cart_only())
            with store(cart, folder, ("warm",)) as (_, read, _, _, servers):
                print(json.dumps(benchmark(read, servers["warm"])))
