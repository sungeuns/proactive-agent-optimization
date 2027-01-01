"""HTTP within a temporary private network namespace. Synthetic carts only."""

import gzip
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from http.client import HTTPResponse
from itertools import product
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_shelfstart_woo_live as shop
from .woo import quote_http, runtime

HERE = Path(__file__).parent
EDGE = HERE / "catch_renew_crossing_woo.php"
SHELF = HERE / "catch_renew_shelfstart_woo.php"
need = shop.need
HOST = "127.0.0.1"
PREFIX = "/wc/store/v1/"
WRITES = ("cart/update-customer", "cart/add-item")
ARMS = ("cli", "serial", "batch", "one")
PRICES = (96000, 95000, 96000, 95999, 96001, 96000, 95999, 96000)
clock = time.perf_counter_ns


def router(dest, root):
    path = quote_http.quote_router(dest, root / "turns_batch.php")
    source = path.read_text()
    changes = {
        "if (PHP_SAPI !== 'cli-server'": """$allowed=array_intersect($allowed,['cart','cart/update-customer','cart/add-item','batch','lab-quote']);
if (PHP_SAPI !== 'cli-server'""",
        ",'cart/apply-coupon'": "",
        "['POST','POST','POST']": "['POST','POST']",
        "if (in_array($path,['lab-quote','lab-full','lab-keep'],true)) require __DIR__.'/quote_route.php';": "require __DIR__.'/crossing.php';",
    }
    for old, new in changes.items():
        need(source.count(old) == 1)
        source = source.replace(old, new)
    path.write_text(source)
    (dest / "crossing.php").write_bytes(EDGE.read_bytes())
    shelf = SHELF.read_text()
    start = shelf.index("function shelf_cart(")
    stop = shelf.index("if ($input['op']==='close')")
    (dest / "one.php").write_text("<?php\n" + shelf[start:stop])
    return path


@contextmanager
def service(root):
    captured = []
    database = runtime.database

    @contextmanager
    def remember(dest, base, exe, env):
        with database(dest, base, exe, env) as secret:
            captured.append(
                (
                    dest,
                    env
                    | {
                        "OW_LAB": str(dest),
                        "OW_DB_PASS": secret,
                        "OW_SALT": secrets.token_hex(48),
                        "OW_LAB_KEY": secrets.token_hex(24),
                    },
                )
            )
            yield secret

    with (
        patch.object(runtime, "database", remember),
        runtime.store(bytecode=True) as ask,
    ):
        ((dest, env),) = captured
        meta = {"versions": ask("versions"), "ids": ask("shelf", op="setup")}
        meta["change"] = ask(
            "shelf",
            op="change",
            prices=dict(zip(shop.SKUS, PRICES, strict=True)),
            rates={"04524": 4000, "63122": 4001},
            reserve="OW-C",
            out="OW-H",
            extra="OW-F",
        )
        meta["public"] = ask("shelf", op="public")
        env["OW_LAB_ITEM"] = str(meta["ids"]["OW-A"])
        doc = dest / "http"
        doc.mkdir()
        php = runtime.binaries()[-1]
        with socket.socket() as listener:
            listener.bind((HOST, 0))
            port = listener.getsockname()[1]
        cmd = [
            *php,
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
            f"{HOST}:{port}",
            "-t",
            str(doc),
            str(router(dest, root)),
        ]
        proc = subprocess.Popen(
            cmd,
            cwd=doc,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            for _ in range(100):
                need(proc.poll() is None)
                try:
                    with socket.create_connection((HOST, port), timeout=0.3):
                        break
                except ConnectionRefusedError:
                    time.sleep(0.02)
            else:
                raise RuntimeError("Private loopback not ready")
            yield ask, meta, port, env["OW_LAB_KEY"], dest / "metrics"
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            meta["end"] = ask("shelf", op="close")


def decode(status, cart, sku, zone, pid):
    if status == 400:
        code = cart.get("code") or cart["errors"][0]["code"]
        return {"status": 400, "error": code}
    need(
        status == 201
        and cart["items_count"] == 1
        and not cart["errors"]
        and not cart["coupons"]
    )
    (item,) = cart["items"]
    need((item["id"], item["sku"], item["quantity"]) == (pid, sku, 1))
    need(
        cart["has_calculated_shipping"] and cart["shipping_address"]["postcode"] == zone
    )
    (package,) = cart["shipping_rates"]
    (rate,) = package["shipping_rates"]
    t = cart["totals"]
    need(
        rate["selected"]
        and rate["method_id"] == "flat_rate"
        and rate["price"] == t["total_shipping"]
    )
    need(
        t["currency_code"] == "KRW"
        and t["currency_minor_unit"] == 0
        and t["total_tax"] == t["total_discount"] == "0"
    )
    unit, shipping, fee, total = [
        int(t[f"total_{k}"]) for k in ("items", "shipping", "fees", "price")
    ]
    need(unit + shipping + fee == total and unit == int(item["totals"]["line_total"]))
    return {
        "status": 201,
        "unit": unit,
        "shipping": shipping,
        "fee": fee,
        "total": total,
    }


def request(port, key, headers, trace, lag, route, body=None):
    verb = "GET" if body is None else "POST"
    raw = b"" if body is None else json.dumps(body, separators=(",", ":")).encode()
    fields = {
        "Host": f"{HOST}:{port}",
        "Connection": "close",
        "X-OW-Lab": key,
        "Accept-Encoding": "gzip",
        **headers,
    }
    if body is not None:
        fields.update(
            {"Content-Type": "application/json", "Content-Length": str(len(raw))}
        )
    need(all("\n" not in v and "\r" not in v for v in fields.values()))
    packet = (
        f"{verb} /wp-json{PREFIX}{route} HTTP/1.1\r\n"
        + "".join(f"{k}: {v}\r\n" for k, v in fields.items())
        + "\r\n"
    ).encode() + raw
    before = clock()
    if lag:
        time.sleep(lag / 2000)
    sent = clock()
    with socket.create_connection((HOST, port), timeout=10) as sock:
        sock.sendall(packet)
        with sock.makefile("rb") as stream:
            response = stream.read(1024**2)
    received = clock()
    if lag:
        time.sleep(lag / 2000)
    after = clock()
    need(len(response) < 1024**2)
    with HTTPResponse(quote_http.Memory(response)) as reply:
        reply.begin()
        if reply.status not in (200, 201, 207, 400):
            raise ValueError(f"Unexpected status {route} {reply.status}")
        need(reply.getheader("Content-Encoding") == "gzip")
        data = reply.read()
        doc = json.loads(gzip.decompress(data))
        trace.append(
            [
                verb,
                route,
                reply.status,
                len(packet),
                len(response),
                len(data),
                sent - before,
                received - sent,
                after - received,
            ]
        )
        if route == "lab-quote":
            need(
                not any(
                    reply.getheader(k)
                    for k in ("Nonce", "Cart-Token", "Set-Cookie", "X-WP-Nonce")
                )
            )
            need(reply.getheader("Cache-Control") == "private, no-store")
        else:
            for k in ("Nonce", "Cart-Token"):
                if reply.getheader(k):
                    headers[k] = reply.getheader(k)
            need(all(headers.get(k) for k in ("Nonce", "Cart-Token")))
        return reply.status, doc


def run_one(ctx, arm, sku, zone, lag):
    ask, meta, port, key, _ = ctx
    pid = meta["ids"][sku]
    trace, headers = [], {}

    def call(route, body=None):
        return request(port, key, headers, trace, lag, route, body)

    before = clock()
    if arm == "cli":
        result = ask("shelf", op="cart", sku=sku, zone=zone)
        del result["started"], result["finished"]
    elif arm == "one":
        code, result = call("lab-quote", {"sku": sku, "zone": zone})
        need(
            code == 200
            and result.pop("sku") == sku
            and result.pop("zone") == zone
            and result.pop("quantity") == 1
            and result.pop("currency") == "KRW"
        )
    else:
        status, cart = call("cart")
        need(status == 200 and cart["items"] == [] and not cart["coupons"])
        addr = {"country": "KR", "state": "", "postcode": zone}
        writes = (
            {"shipping_address": addr, "billing_address": addr},
            {"id": pid, "quantity": 1},
        )
        if arm == "batch":
            steps = [
                {
                    "method": "POST",
                    "path": PREFIX + route,
                    "headers": {"Nonce": headers["Nonce"]},
                    "body": data,
                }
                for route, data in zip(WRITES, writes, strict=True)
            ]
            status, doc = call("batch", {"requests": steps, "validation": "normal"})
            need(status == 207)
            one, two = doc["responses"]
            code, empty = one["status"], one["body"]
            status, cart = two["status"], two["body"]
        else:
            code, empty = call(WRITES[0], writes[0])
            status, cart = call(WRITES[1], writes[1])
        need(
            code == 200
            and not empty["items"]
            and empty["shipping_address"]["postcode"] == zone
        )
        result = decode(status, cart, sku, zone, pid)
    return {"arm": arm, "ns": clock() - before, "bill": result, "trace": trace}


def study(root, rep, probe):
    with service(root) as ctx:
        _, meta, _, _, log = ctx
        for arm in ARMS:
            print("warmup", arm, file=sys.stderr, flush=True)
            run_one(ctx, arm, "OW-A", "04524", 0)
        warm = len(log.read_text().splitlines())
        need(warm == 6)
        combos = list(product(shop.ZONES, (0, 100), shop.SKUS))
        if rep:
            combos.reverse()
        if probe:
            combos = [("63122", 0, k) for k in ("OW-C", "OW-F", "OW-H")]
        cases = []
        for i, (zone, lag, sku) in enumerate(combos):
            j = (i + rep * 2) % 4
            rows = [run_one(ctx, a, sku, zone, lag) for a in ARMS[j:] + ARMS[:j]]
            cases.append({"zone": zone, "lag": lag, "sku": sku, "rows": rows})
            if i % 4 == 0 or probe:
                print(
                    rep,
                    zone,
                    lag,
                    sku,
                    [(r["arm"], round(r["ns"] / 1e6), r["bill"]) for r in rows],
                    file=sys.stderr,
                    flush=True,
                )
        meta["cases"] = cases
        meta["metrics"] = [json.loads(s) for s in log.read_text().splitlines()[warm:]]
        need(len(meta["metrics"]) == 6 * len(cases))
    return meta


def main():
    need(
        sys.argv[1:] in (["--probe"], ["--run"])
        and socket.if_nameindex() == [(1, "lo")]
        and HERE == Path("/lab/optional")
    )
    os.umask(0o077)
    root = runtime.HERE
    src = (root / "bootstrap.php").read_text()
    tag = "if ($role==='store_return')"
    need(src.count(tag) == 1)
    probe = sys.argv[1:] == ["--probe"]
    with tempfile.TemporaryDirectory() as tmp, patch.object(runtime, "HERE", Path(tmp)):
        (runtime.HERE / "bootstrap.php").write_text(src.replace(tag, shop.HOOK + tag))
        (runtime.HERE / "shelf.php").write_bytes(SHELF.read_bytes())
        (runtime.HERE / "patch.php").write_bytes((root / "patch.php").read_bytes())
        doc = {"runs": [study(root, i, probe) for i in range(1 if probe else 2)]}
    if not probe:
        print(json.dumps(doc, separators=(",", ":")))


if __name__ == "__main__":
    main()
