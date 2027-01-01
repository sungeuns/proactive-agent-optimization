"""Private Store API cart reads on an isolated loopback. Synthetic sessions only."""

import json
import secrets
import socket
import subprocess
import tempfile
import time
from contextlib import contextmanager
from hashlib import sha256
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from .woo import runtime

ROOT = runtime.ROOT
HERE = Path(__file__).resolve().parent
BOOT = runtime.HERE / "bootstrap.php"
SERVER = runtime.HERE / "turns_batch.php"
PHP = HERE / "catch_renew_cartlink_native.php"
PLAN = ROOT / "research/catch-renew-cartlink-native-plan.ko.md"
GUARD = ROOT / "research/catch-renew-cartlink-native-guard-plan.ko.md"
RUN = HERE / "catch_renew_cartlink_native_run.sh"
LO = "127.0.0.1"
SKU = "CL-01"


def need(x):
    if not x:
        raise ValueError("CartLink isolated trial mismatch")


def pins():
    return {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (
            Path(__file__),
            PHP,
            PLAN,
            GUARD,
            BOOT,
            SERVER,
            RUN,
            Path(runtime.__file__),
        )
    }


@contextmanager
def shop(*, page=None, plugin=None):
    """Serve a local HTML fixture and optional mu-plugin in a disposable store."""
    captured = []
    old = runtime.database

    @contextmanager
    def remember(dest, base, exe, env):
        with old(dest, base, exe, env) as secret:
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

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        txt = BOOT.read_text()
        spot = "if ($role==='sale_card') {"
        need(txt.count(spot) == 1)
        (root / "bootstrap.php").write_text(
            txt.replace(
                spot, "if ($role==='cartlink') require __DIR__.'/store.php';\n" + spot
            )
        )
        (root / "store.php").write_bytes(PHP.read_bytes())
        router = SERVER.read_text()
        if page is not None:
            (root / "index.html").write_bytes(page)
            spot = "$uri = ow_projection_path($_SERVER['REQUEST_URI'] ?? '');"
            need(router.count(spot) == 1)
            router = router.replace(
                spot,
                spot
                + """
$cartlink_page=$uri==='/' && $_SERVER['REQUEST_METHOD']==='GET';
if ($cartlink_page) $uri=$prefix.'cart';
""",
            )
            spot = "if ($path === 'batch') {"
            need(router.count(spot) == 1)
            router = router.replace(
                spot,
                """if ($cartlink_page) {
    header('Content-Type: text/html; charset=utf-8');
    header('Cache-Control: no-store');
    readfile(__DIR__.'/index.html');
    return;
}
"""
                + spot,
            )
        marker = "if (PHP_SAPI !== 'cli-server'"
        need(router.count(marker) == 1)
        (root / "router.php").write_text(
            router.replace(
                marker,
                """if ($_SERVER['REQUEST_METHOD']==='POST') $allowed[]='cart/select-shipping-rate';
$allowed=array_intersect($allowed,['products/'.getenv('OW_LAB_ITEM'),'cart','cart/update-customer','cart/add-item','cart/apply-coupon','cart/select-shipping-rate']);
"""
                + marker,
            )
        )
        with (
            patch.object(runtime, "database", remember),
            patch.object(runtime, "HERE", root),
            runtime.store(bytecode=True) as run,
        ):
            ((dest, env),) = captured
            pid, methods = run("cartlink", action="setup")
            env["OW_LAB_ITEM"] = str(pid)
            if plugin is not None:
                plugins = dest / "wordpress/wp-content/mu-plugins"
                plugins.mkdir(exist_ok=True)
                (plugins / "cartlink.php").write_bytes(
                    plugin(pid) if callable(plugin) else plugin
                )
            doc = dest / "http"
            doc.mkdir(mode=0o700)
            with socket.socket() as link:
                link.bind((LO, 0))
                port = link.getsockname()[1]
            php = runtime.binaries()[-1]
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
                f"{LO}:{port}",
                "-t",
                str(doc),
                str(root / "router.php"),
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
                        with socket.create_connection((LO, port), timeout=0.2):
                            break
                    except ConnectionRefusedError:
                        time.sleep(0.025)
                else:
                    raise RuntimeError("Loopback server did not start")
                yield run, pid, methods, port, env["OW_LAB_KEY"]
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()


def ms():
    return time.time_ns() // 1000000


def clean(cart):
    # Preserve native booleans, nulls, monetary strings, errors and package membership.
    def safe(v):
        if isinstance(v, list):
            return [safe(x) for x in v]
        if isinstance(v, dict):
            return {
                k: {"country": x["country"]}
                if k in {"destination", "shipping_address", "billing_address"}
                else (
                    "0" * 32
                    if k in {"key", "item_key"} and "quantity" in v
                    else safe(x)
                )
                for k, x in v.items()
                if k
                not in {
                    "permalink",
                    "images",
                    "cross_sells",
                }
            }
        return v

    data = safe(cart)
    need(
        all(
            x not in json.dumps(data).lower()
            for x in (
                "http:",
                "https:",
                "postcode",
                "token",
                "nonce",
                "email",
                "/tmp/",
                "@",
            )
        )
    )
    return data


class Client:
    def __init__(self, port, key):
        self.port = port
        self.headers = {
            "Connection": "close",
            "X-Ow-Lab": key,
            "Content-Type": "application/json",
            "Accept-Encoding": "identity",
        }
        self.calls = []

    def call(self, route="", payload=None):
        method = "GET" if payload is None else "POST"
        need((route == "") == (method == "GET"))
        conn = HTTPConnection(LO, self.port, timeout=10)
        sent = ms()
        try:
            conn.request(
                method,
                "/wp-json/wc/store/v1/cart" + route,
                None if payload is None else json.dumps(payload),
                self.headers,
            )
            res = conn.getresponse()
            raw = res.read(1024**2)
            done = ms()
            need(
                len(raw) < 1024**2
                and res.status == (201 if route == "/add-item" else 200)
            )
            need(res.getheader("Cart-Token") and res.getheader("Nonce"))
            self.headers.update({k: res.getheader(k) for k in ("Cart-Token", "Nonce")})
            self.calls.append([route, res.status])
            return {
                "sent": sent,
                "done": done,
                "bytes": len(raw),
                "status": res.status,
                "cart": clean(json.loads(raw)),
            }
        finally:
            conn.close()


def product(port, key, pid):
    conn = HTTPConnection(LO, port, timeout=10)
    sent = ms()
    try:
        conn.request(
            "GET",
            f"/wp-json/wc/store/v1/products/{pid}",
            headers={"X-OW-Lab": key, "Connection": "close"},
        )
        res = conn.getresponse()
        raw = res.read(1024**2)
        done = ms()
        d = json.loads(raw)
        report = {"sent": sent, "done": done, "status": res.status, "bytes": len(raw)}
        if res.status != 200:
            return report | {"code": d.get("code")}, False
        fields = (
            "id",
            "sku",
            "is_purchasable",
            "is_in_stock",
            "is_on_backorder",
            "on_sale",
        )
        item = {k: d[k] for k in fields}
        price = {
            k: d["prices"][k] for k in ("currency_code", "currency_minor_unit", "price")
        }
        return report | {"product": item | price}, (
            [item[k] for k in fields] == [pid, SKU, True, True, False, True]
            and list(price.values()) == ["KRW", 0, "95000"]
        )
    finally:
        conn.close()


def trial(run, pid, methods, port, key):
    terms = {}
    cases = {}
    sessions = []
    base = int(time.time())

    def action(k, **kw):
        return run("cartlink", action=k, id=pid, **kw)

    def set_terms(**kw):
        nonlocal terms
        terms = {
            "start": base - 300,
            "end": base + 600,
            "sale": 95000,
            "stock": 7,
            "status": "publish",
            "shipping": 5000,
            "threshold": 130000,
            "virtual": False,
            "vat": False,
            "backorders": False,
        } | kw
        need(action("terms", **terms) == [pid])

    def fresh(rate=None, coupon=False):
        c = Client(port, key)
        need(not c.call()["cart"]["items"])
        addr = {"country": "KR", "postcode": "04524", "city": "", "state": ""}
        c.call("/update-customer", {"billing_address": addr, "shipping_address": addr})
        c.call("/add-item", {"id": pid, "quantity": 1})
        if rate:
            c.call("/select-shipping-rate", {"package_id": 0, "rate_id": rate})
        if coupon:
            c.call("/apply-coupon", {"code": "sim3000"})
        need(action("pin")[:3] == [1, 1, int(coupon)])
        sessions.append([x[:] for x in c.calls])
        return c

    def get(name, c, at=None):
        if at is not None:
            time.sleep(max(0, at + 0.02 - time.time()))
        before = action("observe")
        res = c.call()
        if at is not None:
            need(at == before["time"] == res["sent"] // 1000 == res["done"] // 1000)
        after = action("session")
        cases[name] = {
            "session": len(sessions),
            "terms": terms,
            "before": before,
            "after": after,
            **res,
        }

    set_terms()
    c = fresh()
    get("active", c)
    get("repeat", c)
    for name, params in [
        ("pricePlusOne", {"sale": 95001}),
        ("priceLower", {"sale": 94000}),
        ("canceled", {"sale": None}),
        ("shippingPlusOne", {"shipping": 5001}),
        ("shippingBack", {}),
        ("lastUnit", {"stock": 1}),
        ("out", {"stock": 0}),
        ("outAgain", {"stock": 0}),
        ("restored", {}),
    ]:
        if name != "outAgain":
            set_terms(**params)
        get(name, c)
    c = fresh()
    set_terms(stock=0, backorders=True)
    get("backorder", c)
    set_terms()
    get("restocked", c)
    set_terms(status="draft")
    get("draft", c)
    get("draftAgain", c)
    set_terms()
    get("republished", c)
    set_terms(threshold=90000)
    for name, rate in [
        ("free", "free_shipping:" + str(methods[1])),
        ("paid", "flat_rate:" + str(methods[0])),
    ]:
        c = fresh(rate)
        get(name, c)
    set_terms(virtual=True)
    c = fresh()
    get("virtual", c)
    set_terms()
    c = fresh(coupon=True)
    get("coupon", c)
    action("invalidate")
    get("expiredCoupon", c)
    get("couponGone", c)
    start = int(time.time()) + 5
    set_terms(start=start, end=start + 4)
    c = fresh()
    for name, sec in [
        ("before", start - 1),
        ("start", start),
        ("inside", start + 2),
        ("atEnd", start + 4),
        ("after", start + 5),
    ]:
        get(name, c, sec)
    first_sessions = len(sessions)
    comparison = {}
    for policy in ("direct", "public"):
        group = {}
        for name, params in [
            ("active", {}),
            ("pricePlusOne", {"sale": 95001}),
            ("shippingPlusOne", {"shipping": 5001}),
            ("canceled", {"sale": None}),
            ("out", {"stock": 0}),
            ("backorder", {"stock": 0, "backorders": True}),
            ("draft", {"status": "draft"}),
            ("lateDraft", {}),
            ("expiredCoupon", {}),
        ]:
            set_terms()
            if name == "expiredCoupon":
                action("restore")
            c = fresh(coupon=name == "expiredCoupon")
            if params:
                set_terms(**params)
            if name == "expiredCoupon":
                action("invalidate")
            initial = action("session")
            public, allow = (
                product(port, key, pid) if policy == "public" else (None, True)
            )
            mid = action("session")
            if name == "lateDraft":
                set_terms(status="draft")
            before = action("observe")
            res = c.call() if allow else None
            after = action("session")
            group[name] = {
                "session": len(sessions),
                "terms": terms,
                "initial": initial,
                "public": public,
                "mid": mid,
                "before": before,
                "response": res,
                "after": after,
            }
        comparison[policy] = group
    action("tax")
    set_terms(vat=True)
    c = fresh()
    get("taxed", c)
    return {
        "comparison": comparison,
        "initialSessions": first_sessions,
        "versions": run("versions"),
        "sku": SKU,
        "product": pid,
        "sessions": sessions,
        "cases": cases,
    }


def measure():
    need(Path.cwd() == Path("/lab") and socket.if_nameindex() == [(1, "lo")])
    sources = pins()
    with shop() as args:
        output = trial(*args)
    need(pins() == sources)
    return {"inputs": sources, "packages": runtime.PACKAGES, **output}


if __name__ == "__main__":
    print(json.dumps(measure(), ensure_ascii=False, indent=2))
