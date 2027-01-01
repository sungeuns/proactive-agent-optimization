"""Independent guest quotes via loopback HTTP in an ephemeral WordPress store."""

import argparse
import importlib.util
import json
import secrets
import socket
import subprocess
import time
from contextlib import contextmanager
from http.client import HTTPConnection
from itertools import product
from statistics import median

from . import runtime
from .prices import require
from .zone_coupon import check

RESULT = runtime.ROOT / "results/turns-batch.json"
MODES = ("serial", "batch", "shared_serial", "shared_batch")
PRICES = (99999, 100000, 110000)
ZONES = ("KR", "JP")
PATHS = ("cart/update-customer", "cart/add-item", "cart/apply-coupon")
PREFIX = "/wc/store/v1/"


@contextmanager
def fixture(*, quote_lab=False):
    spec = importlib.util.spec_from_file_location("ow_turns_batch", runtime.__file__)
    local = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(local)
    params = []

    @contextmanager
    def remember(dest, base, exe, env):
        with runtime.database(dest, base, exe, env) as secret:
            params.append(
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

    local.database = remember
    with local.store(bytecode=True) as ask:
        pid = ask("seed", items=[{"sku": "UTC", "price": 100000}], before_coupon=False)[
            "ids"
        ]["UTC"]
        ask("zones", op="setup")
        ((dest, env),) = params
        env["OW_LAB_ITEM"] = str(pid)
        doc = dest / "http"
        doc.mkdir(mode=0o700)
        with socket.socket() as link:
            link.bind(("127.0.0.1", 0))
            port = link.getsockname()[1]
        php = runtime.binaries()[-1]
        router = runtime.HERE / "turns_batch.php"
        if quote_lab:
            from .quote_http import quote_router

            router = quote_router(dest, router)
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
            f"127.0.0.1:{port}",
            "-t",
            str(doc),
            str(router),
        ]
        server = subprocess.Popen(
            cmd,
            cwd=doc,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            for _ in range(80):
                require(server.poll() is None, "Local service exited")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                        break
                except ConnectionRefusedError:
                    time.sleep(0.025)
            else:
                raise RuntimeError("Local server did not start")
            yield ask, pid, port, env["OW_LAB_KEY"], dest / "metrics"
        finally:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()


def address(zone):
    return {
        "country": zone,
        "state": "JP13" if zone == "JP" else "",
        "postcode": "1000001" if zone == "JP" else "04524",
    }


def require_cart(cart, pid, zone, coupon, filled=True):
    require(not cart["errors"], "Cart reported errors")
    require(cart["items_count"] == len(cart["items"]) == int(filled), "Quantity")
    require(
        [v["code"] for v in cart["coupons"]] == ([coupon] if coupon else []), "Coupon"
    )
    if zone:
        for k, v in address(zone).items():
            require(
                cart["shipping_address"][k].replace("-", "") == v, "Wrong destination"
            )
    if not filled:
        return None
    (item,) = cart["items"]
    require(
        item["id"] == pid and item["sku"] == "UTC" and item["quantity"] == 1,
        "Wrong product",
    )
    require(cart["needs_shipping"] and cart["has_calculated_shipping"], "Unquoted")
    (package,) = cart["shipping_rates"]
    (selected,) = [r for r in package["shipping_rates"] if r["selected"] is True]
    totals = cart["totals"]
    require(selected["price"] == totals["total_shipping"], "Wrong shipping method")
    return {
        "status": "ready",
        "sku": "UTC",
        "currency": totals["currency_code"],
        "decimals": totals["currency_minor_unit"],
        "count": cart["items_count"],
        "shipping": int(totals["total_shipping"]),
        "discount": int(totals["total_discount"]),
        "tax": int(totals["total_tax"]),
        "total": int(totals["total_price"]),
        "coupon_applied": bool(coupon),
    }


class Guest:
    def __init__(self, port, key, pid, metrics, counts):
        self.port = port
        self.headers = {"X-OW-Lab": key, "Content-Type": "application/json"}
        self.pid = pid
        self.counts = counts
        self.metrics = metrics
        self.trace = []
        self.sent = []
        self.project = False

    def path(self, route):
        path = PREFIX + route
        if not self.project or route == "batch":
            return path
        fields = "items,items_count,coupons,errors"
        if route.startswith("products/"):
            fields = (
                "id,sku,type,prices.price,is_in_stock,is_purchasable,is_on_backorder"
            )
        elif route != "cart":
            fields += ",shipping_address.country,shipping_address.state,shipping_address.postcode"
            if route != PATHS[0]:
                fields += ",needs_shipping,has_calculated_shipping,shipping_rates,totals.currency_code,totals.currency_minor_unit,totals.total_shipping,totals.total_tax,totals.total_price,totals.total_discount"
        return path + "?_fields=" + fields

    def call(self, route, body=None):
        raw = (
            json.dumps(body, separators=(",", ":")).encode()
            if body is not None
            else None
        )
        url = "/wp-json" + self.path(route)
        self.sent.append(len(url) + len(raw or b""))
        conn = HTTPConnection("127.0.0.1", self.port, timeout=20)
        start = time.perf_counter_ns()
        try:
            conn.request(
                "GET" if raw is None else "POST",
                url,
                raw,
                self.headers,
            )
            response = conn.getresponse()
            buf = response.read()
            elapsed = (time.perf_counter_ns() - start) // 1000
        finally:
            conn.close()
        status = response.status
        require(status in (200, 201, 207, 400), f"Unexpected {route} status {status}")
        data = json.loads(buf)
        for k in ("Nonce", "Cart-Token"):
            value = response.getheader(k)
            if value:
                self.headers[k] = value
        if route == "cart":
            require(
                all(self.headers.get(k) for k in ("Cart-Token", "Nonce")),
                "Missing guest headers",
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
            raise RuntimeError("Missing HTTP measurements")
        self.trace.append(
            [
                "products" if route.startswith("products/") else route,
                status,
                len(buf),
                elapsed,
                *json.loads(lines[-1]),
            ]
        )
        return status, data

    def lookup(self, price):
        status, p = self.call(f"products/{self.pid}")
        require(
            status == 200
            and p["id"] == self.pid
            and p["sku"] == "UTC"
            and p["type"] == "simple"
            and p["prices"]["price"] == str(price)
            and p["is_in_stock"]
            and p["is_purchasable"]
            and not p["is_on_backorder"],
            "Product unavailable",
        )

    def begin(self):
        status, d = self.call("cart")
        require(status == 200, "No empty cart")
        require_cart(d, self.pid, None, "", False)

    def writes(self, zone, coupon, mode, validation="normal"):
        a = address(zone)
        bodies = [
            {"shipping_address": a, "billing_address": a},
            {"id": self.pid, "quantity": 1},
            {"code": coupon},
        ]
        if mode in ("serial", "shared_serial"):
            steps = [
                self.call(route, body)
                for route, body in zip(PATHS, bodies, strict=True)
            ]
        else:
            requests = [
                {
                    "method": "POST",
                    "path": self.path(route),
                    "body": body,
                    "headers": {"Nonce": self.headers["Nonce"]},
                }
                for route, body in zip(PATHS, bodies, strict=True)
            ]
            status, d = self.call(
                "batch", {"requests": requests, "validation": validation}
            )
            require(status == 207 and len(d["responses"]) == 3, "Incomplete batch")
            steps = [(r["status"], r["body"]) for r in d["responses"]]
            last = d["responses"][-1]["headers"]
            for k in ("Nonce", "Cart-Token"):
                if last.get(k):
                    self.headers[k] = last[k]
        codes = [s for s, _ in steps]
        require(codes[0] == 200 and codes[1] in (200, 201), f"Cart steps {codes}")
        require_cart(steps[0][1], self.pid, zone, "", False)
        plain = require_cart(steps[1][1], self.pid, zone, "")
        if codes[2] == 400:
            require(
                steps[2][1]["code"] == "woocommerce_rest_cart_coupon_error",
                "Unexpected coupon error",
            )
            quote = None
        else:
            require(codes[2] == 200, f"Coupon status {codes[2]}")
            quote = require_cart(steps[2][1], self.pid, zone, coupon)
        return {
            "calls": list(self.trace),
            "status": codes,
            "plain": plain,
            "quote": quote,
        }

    def resume(self, zone, coupon):
        status, d = self.call("cart")
        require(status == 200, "Missing session")
        return require_cart(d, self.pid, zone, coupon)


def trial_order(repeat, case):
    modes = MODES[case % 4 :] + MODES[: case % 4]
    return modes if not repeat else modes[::-1]


def observe():
    with fixture() as (ask, pid, port, key, stats):
        count = [0]
        tokens = set()

        def new():
            return Guest(port, key, pid, stats, count)

        def independent(g):
            g.begin()
            handle = g.headers["Cart-Token"]
            require(handle not in tokens, "Repeated guest handle")
            tokens.add(handle)

        for mode in ("serial", "batch"):
            guest = new()
            guest.lookup(100000)
            independent(guest)
            guest.writes("KR", "save10", mode)
            guest.resume("KR", "save10")
        out = {
            "versions": ask("versions"),
            "warm_requests": count[0],
            "normal": [],
            "controls": [],
        }
        for repeat in (0, 1):
            for i, (price, before) in enumerate(product(PRICES, (False, True))):
                ask("update", id=pid, price=price)
                for z, flag in (("KR", before), ("JP", not before)):
                    ask("zones", op="set", country=z, before_coupon=flag)
                data = ask("zones", op="read", id=pid)
                controls = {
                    z: ask("rest", id=pid, coupon="save10", **address(z)) for z in ZONES
                }
                case = {
                    "repeat": repeat,
                    "product": data,
                    "reference": controls,
                    "arms": [],
                }
                restore = []
                zones = ZONES if not repeat else ZONES[::-1]
                for mode in trial_order(repeat, i):
                    public = new()
                    shared = mode.startswith("shared_")
                    if shared:
                        public.lookup(price)
                    arm = {"mode": mode, "common": public.trace, "guests": []}
                    for zone in zones:
                        g = new()
                        if not shared:
                            g.lookup(price)
                        independent(g)
                        row = g.writes(zone, "save10", mode)
                        require(
                            row["quote"] == controls[zone],
                            "Local HTTP and internal checkout differ",
                        )
                        row["zone"] = zone
                        arm["guests"].append(row)
                        restore.append((g, row))
                    case["arms"].append(arm)
                for g, row in restore:
                    row["again"] = g.resume(row["zone"], "save10")
                    row["resume_call"] = g.trace[-1]
                    require(row["again"] == row["quote"], "Session mismatch")
                require(ask("zones", op="read", id=pid) == data, "Terms changed")
                out["normal"].append(case)
                print("checked", repeat, price, before, count[0], flush=True)
        ask("update", id=pid, price=100000)
        controls = []
        for z, coupon, mode in product(
            ZONES, ("ended", "notissued"), ("serial", "batch", "strict")
        ):
            g = new()
            g.lookup(100000)
            independent(g)
            rule = "require-all-validate" if mode == "strict" else "normal"
            row = g.writes(z, coupon, mode, rule)
            require(row["quote"] is None, "Invalid coupon accepted")
            row.update(zone=z, coupon=coupon, mode=mode)
            controls.append((g, row))
        for g, row in controls:
            row["again"] = g.resume(row["zone"], "")
            row["resume_call"] = g.trace[-1]
            require(row["again"] == row["plain"], "Unexpected partial cart")
            out["controls"].append(row)
        out["independent"] = len(tokens)
        out["requests"] = count[0]
        out["orders"] = ask("orders")["count"]
        return out


def totals(data):
    out = {}
    for mode in MODES:
        arms = [
            arm
            for case in data["normal"]
            for arm in case["arms"]
            if arm["mode"] == mode
        ]
        samples = [r for arm in arms for r in arm["guests"]]
        private = [c for row in samples for c in row["calls"]]
        all_calls = private + [c for arm in arms for c in arm["common"]]
        out[mode] = {
            "http": len(all_calls),
            "individual_http": len(private),
            "callbacks": sum(c[4] for c in all_calls),
            "bytes": sum(c[2] for c in all_calls),
            "us": sum(c[3] for c in all_calls),
            "median_individual_us": median(
                sum(c[3] for c in r["calls"]) for r in samples
            ),
            "initial_sql": sum(c[5] for c in all_calls),
            "sql": sum(c[6] for c in all_calls),
            "cpu_us": sum(c[7] for c in all_calls),
        }
    return out


def validate_call(row, path, status=200):
    name, code, _, _, calls, boot, sql, _ = row
    require((name, code) == (path, status), "Unexpected HTTP status or route")
    require(calls == (4 if path == "batch" else 1), "Missing route callback")
    require(
        all(type(n) is int and n > 0 for n in row[1:]) and sql >= boot,
        "Invalid measurements",
    )


def validate_guest(row, mode, price, terms, valid):
    require(
        row["status"] == [200, 201, 200 if valid else 400], "Invalid subrequest result"
    )
    expected = [] if mode.startswith("shared_") else [("products", 200)]
    expected.append(("cart", 200))
    if mode in ("serial", "shared_serial"):
        expected.extend(zip(PATHS, row["status"], strict=True))
    else:
        expected.append(("batch", 207))
    for call, (path, status) in zip(row["calls"], expected, strict=True):
        validate_call(call, path, status)
    validate_call(row["resume_call"], "cart")
    check(row["plain"], price, terms, "none")
    if valid:
        check(row["quote"], price, terms, "save10")
    else:
        require(row["quote"] is None, "Invalid coupon used")
    require(
        row["again"] == (row["quote"] if valid else row["plain"]),
        "Unexpected resumed cart",
    )


def verify(data):
    require(
        data["versions"]["woocommerce"] == "11.4.1"
        and data["versions"]["wordpress"] == "7.2",
        "Pinned versions changed",
    )
    require(data["warm_requests"] == 10 and data["orders"] == 0, "Check preparation")
    expected = product((0, 1), PRICES, (False, True))
    for case, (repeat, price, before) in zip(data["normal"], expected, strict=True):
        require(case["repeat"] == repeat, "Changed order")
        rules = {
            z: {
                "fee": 15000,
                "minimum": 100000,
                "before_coupon": before if z == "KR" else not before,
            }
            for z in ZONES
        }
        require(
            case["product"]
            == {"price": price, "sku": "UTC", "stock": True, "zones": rules},
            "Wrong product data",
        )
        for z in ZONES:
            check(case["reference"][z], price, rules[z], "save10")
        order = trial_order(repeat, PRICES.index(price) * 2 + int(before))
        for arm, mode in zip(case["arms"], order, strict=True):
            require(arm["mode"] == mode, "Wrong comparison order")
            require(
                len(arm["common"]) == int(mode.startswith("shared_")),
                "Shared cost missing",
            )
            for call in arm["common"]:
                validate_call(call, "products")
            for row, z in zip(
                arm["guests"], ZONES[::-1] if repeat else ZONES, strict=True
            ):
                require(
                    row["zone"] == z and row["quote"] == case["reference"][z],
                    "Internal and external disagreement",
                )
                validate_guest(row, mode, price, rules[z], True)
    checks = product(ZONES, ("ended", "notissued"), ("serial", "batch", "strict"))
    for row, (z, coupon, mode) in zip(data["controls"], checks, strict=True):
        require(
            (row["zone"], row["coupon"], row["mode"]) == (z, coupon, mode),
            "Wrong negative test",
        )
        validate_guest(
            row,
            mode,
            100000,
            {"fee": 15000, "minimum": 100000, "before_coupon": z == "KR"},
            False,
        )
    require(data["independent"] == 110 and data["requests"] == 522, "Incomplete runs")


def canonical(data):
    return (json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n").encode()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--measure", action="store_true")
    args = p.parse_args()
    if args.measure:
        require(not RESULT.exists(), "Existing measurements")
        data = observe()
        verify(data)
        with RESULT.open("xb") as f:
            f.write(canonical(data))
    else:
        data = json.loads(RESULT.read_bytes())
        verify(data)
    require(RESULT.read_bytes() == canonical(data), "Noncanonical report")
    for name, metrics in totals(data).items():
        print(name, metrics)
