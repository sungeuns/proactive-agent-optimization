"""Measure real HTTP bytes without recording bodies, credentials or session handles."""

import argparse
import json
import shutil
import time
from contextlib import contextmanager
from email.parser import BytesHeaderParser
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from types import FunctionType, SimpleNamespace

from . import runtime
from . import turns_batch as lab
from .basket_store import insert
from .prices import require

RESULT = runtime.ROOT / "results/quote-reuse.json"
ARMS = ("fresh", "read", "repair")
PROFILES = ("matched", "omitted", "other")
STEPS = (
    "start",
    "unchanged",
    "up",
    "edge",
    "down",
    "before",
    "fee",
    "more",
    "stockout",
    "stock",
    "raise",
    "lower",
    "spent",
    "return",
    "restrict",
    "still",
    "open",
    "expire",
    "renew",
    "same",
)
BYTES = ("request_header", "request_body", "response_header", "response_body")


@contextmanager
def fixture(*, compact=False, short=False):
    # Copy only the private templates. No source or shared module is modified.
    with TemporaryDirectory(prefix="ow-quotes-", dir="/tmp") as tmp:
        dest = Path(tmp)
        for name in ("fixture", "patch", "zones", "quote_reuse"):
            shutil.copyfile(runtime.HERE / (name + ".php"), dest / (name + ".php"))
        base = (runtime.HERE / "bootstrap.php").read_text()
        (dest / "bootstrap.php").write_text(
            insert(
                base,
                "if ($role==='rest') {",
                """if ($role==='adjust') {
    require __DIR__.'/quote_reuse.php';
    ow_reply(qr_change($input['op']));
}
""",
            )
        )
        router = (runtime.HERE / "turns_batch.php").read_text()
        if compact:
            require(router.count("[a-z_,.]") == 1, "Unknown field guard")
            router = router.replace("[a-z_,.]", "[a-z0_,.]")
        if short:
            router = insert(
                router,
                "require ABSPATH.'wp-settings.php';",
                """foreach (['wc_session_expiration'=>8, 'wc_session_expiring'=>6] as $name=>$seconds) {
    $GLOBALS['wp_filter'][$name][PHP_INT_MAX][]=['function'=>static fn()=>$seconds,'accepted_args'=>0];
}
""",
            )
        (dest / "turns_batch.php").write_text(router)
        overlay = SimpleNamespace(
            HERE=dest,
            __file__=runtime.__file__,
            database=runtime.database,
            binaries=runtime.binaries,
        )
        base_fixture = lab.fixture.__wrapped__
        private = FunctionType(
            base_fixture.__code__, base_fixture.__globals__ | {"runtime": overlay}
        )
        private.__kwdefaults__ = base_fixture.__kwdefaults__
        with contextmanager(private)() as (ask, pid, port, key, _):
            cli = FunctionType(
                ask.__code__, ask.__globals__ | {"HERE": dest}, closure=ask.__closure__
            )
            yield cli, pid, port, key


def change(ask, pid, step):
    if step in ("up", "edge", "down"):
        ask(
            "update", id=pid, price={"up": 110001, "edge": 110000, "down": 100000}[step]
        )
    elif step in ("stockout", "stock"):
        ask("update", id=pid, stock=step == "stock")
    elif step == "before":
        ask("zones", op="set", country="KR", before_coupon=True)
    elif step == "fee":
        ask("terms", cost=8000)
    elif step in (
        "more",
        "raise",
        "lower",
        "spent",
        "return",
        "restrict",
        "open",
        "expire",
        "renew",
    ):
        require(ask("adjust", op=step) == {"ok": True}, "Coupon setup")


class Meter(HTTPConnection):
    sent = 0

    def send(self, data):
        super().send(data)
        self.sent += len(data)


class Quote(lab.Guest):
    def __init__(self, port, key, pid, profile, compact=False):
        self.compact = compact
        super().__init__(port, key, pid, None, None)
        self.profile = profile
        self.zone = "JP" if profile == "other" else "KR"
        self.project = True
        self.reading = False
        self.headers["Connection"] = "close"

    def path(self, route):
        path = super().path(route)
        if not self.compact or route not in lab.PATHS[1:]:
            return path
        return path.replace(
            "items,items_count", "items.0.id,items.0.sku,items.0.quantity,items_count"
        )

    def call(self, route, body=None):
        if route == "batch" and self.profile != "omitted":
            first = body["requests"][0]["body"]
            # Synthetic billing identity only. Never log or return it.
            label = "allowed" if self.profile == "matched" else "other"
            first["billing_address"] = first["billing_address"] | {
                "email": label + "@example.invalid"
            }
        path = self.path(route)
        if route == "cart" and self.reading:
            path = lab.PREFIX + "cart?" + self.path(lab.PATHS[-1]).split("?", 1)[1]
        raw = json.dumps(body, separators=(",", ":")).encode("ascii") if body else None
        conn = Meter("127.0.0.1", self.port, timeout=15)
        try:
            conn.request("POST" if raw else "GET", "/wp-json" + path, raw, self.headers)
            with conn.sock.makefile("rb") as stream:
                reply = stream.read(1 << 20)
        finally:
            conn.close()
        require(0 < len(reply) < 1 << 20, "Unexpected HTTP length")
        head, sep, payload = reply.partition(b"\r\n\r\n")
        statusline, _, header = head.partition(b"\r\n")
        require(
            sep and statusline.startswith(b"HTTP/1.1 "), "Missing HTTP/1.1 response"
        )
        code = int(statusline.split()[1])
        require(code in (200, 201, 207, 400, 401, 403), "Local endpoint failed")
        fields = BytesHeaderParser().parsebytes(header + sep)
        require(
            not fields.get("Transfer-Encoding")
            and not fields.get("Content-Encoding")
            and fields.get("Connection", "").lower() == "close"
            and int(fields.get("Content-Length", len(payload))) == len(payload),
            "Unexpected HTTP framing",
        )
        for k in ("Nonce", "Cart-Token"):
            if fields.get(k):
                self.headers[k] = fields[k]
        size = len(raw or b"")
        self.trace.append(
            {
                "route": "product" if route.startswith("products/") else route,
                "status": code,
                "request_header": conn.sent - size,
                "request_body": size,
                "response_header": len(head) + len(sep),
                "response_body": len(payload),
            }
        )
        return code, json.loads(payload)

    def start(self, used):
        code, p = self.call("products/" + str(self.pid))
        require(
            code == 200
            and p["id"] == self.pid
            and p["sku"] == "UTC"
            and p["type"] == "simple",
            "Product mismatch",
        )
        if not p["is_in_stock"] or not p["is_purchasable"] or p["is_on_backorder"]:
            return {"status": "no_stock"}
        self.begin()
        handle = self.headers["Cart-Token"]
        require(handle not in used, "Guest session reused")
        used.add(handle)
        data = self.writes(self.zone, "save10", "batch")
        self.reading = True
        if not data["quote"]:
            return {"status": "unavailable"}
        return ready(data["quote"])

    def again(self, repair):
        self.trace = []
        code, cart = self.call("cart")
        if code != 200:
            return {"status": "refused"}
        if cart["items_count"] == 0:
            require(not cart["items"] and not cart["coupons"], "Unclear empty state")
            return {"status": "empty"}
        if cart["errors"]:
            return {
                "status": "error",
                "total": int(cart["totals"]["total_price"]),
                "coupon": bool(cart["coupons"]),
            }
        token = "save10" if cart["coupons"] else ""
        quote = lab.require_cart(cart, self.pid, self.zone, token)
        if token:
            return ready(quote)
        if not repair:
            return {"status": "missing", "total": quote["total"]}
        code, cart = self.call("cart/apply-coupon", {"code": "save10"})
        if code == 400:
            require(
                cart["code"] == "woocommerce_rest_cart_coupon_error",
                "Unexpected coupon rejection",
            )
            return {"status": "unavailable"}
        require(code == 200, "Unexpected write")
        return ready(lab.require_cart(cart, self.pid, self.zone, "save10"))


def ready(quote):
    require(
        quote["currency"] == "KRW"
        and quote["decimals"] == quote["tax"] == 0
        and quote["discount"] > 0
        and quote["coupon_applied"],
        "Expected an applied coupon",
    )
    return {k: quote[k] for k in ("status", "total", "shipping", "discount")}


def lifetime():
    with fixture(short=True) as (ask, pid, port, key):
        used = set()
        clients = {}
        rows = []
        for name in ("refresh", "original", "sleep"):
            g = Quote(port, key, pid, "matched")
            q = g.start(used)
            clients[name] = g
            rows.append(
                {"stage": "start", "arm": name, "quote": q, "calls": list(g.trace)}
            )
        original = clients["original"].headers.copy()
        for delay, stage, names in [
            (4, "middle", ("refresh", "original")),
            (5, "later", ("refresh", "original", "sleep")),
            (10, "idle", ("refresh",)),
        ]:
            time.sleep(delay)
            for name in names:
                g = clients[name]
                if name == "original":
                    g.headers = original.copy()
                q = g.again(repair=False)
                print(stage, name, q, g.trace[-1]["status"], flush=True)
                rows.append(
                    {"stage": stage, "arm": name, "quote": q, "calls": list(g.trace)}
                )
        g = Quote(port, key, pid, "matched")
        rows.append(
            {
                "stage": "idle",
                "arm": "fresh",
                "quote": g.start(used),
                "calls": list(g.trace),
            }
        )
        return {
            "versions": ask("versions"),
            "guests": len(used),
            "orders": ask("orders")["count"],
            "rows": rows,
        }


def run(compact=False):
    rows = []
    used = set()
    with fixture(compact=compact) as (ask, pid, port, key):
        ask("zones", op="set", country="JP", before_coupon=True)
        carts = {}
        for index, step in enumerate(STEPS):
            change(ask, pid, step)
            for i, profile in enumerate(PROFILES):
                offset = (index + i) % len(ARMS)
                arms = {}
                for arm in ARMS[offset:] + ARMS[:offset]:
                    if arm == "fresh" or not index:
                        g = Quote(port, key, pid, profile, compact)
                        summary = g.start(used)
                        if arm != "fresh":
                            carts[profile, arm] = g
                    else:
                        g = carts[profile, arm]
                        summary = g.again(arm == "repair")
                    arms[arm] = {"quote": summary, "calls": list(g.trace)}
                print(step, profile, *[arms[k]["quote"] for k in ARMS], flush=True)
                rows.append({"step": step, "profile": profile, "arms": arms})
        return {
            "rows": rows,
            "versions": ask("versions"),
            "guests": len(used),
            "orders": ask("orders")["count"],
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--measure", action="store_true")
    mode.add_argument("--verify", action="store_true")
    mode.add_argument("--offline", action="store_true")
    trial = parser.add_mutually_exclusive_group()
    trial.add_argument("--compact", action="store_true")
    trial.add_argument("--lifetime", action="store_true")
    args = parser.parse_args()
    target = (
        RESULT.with_name("quote-reuse-lifetime.json")
        if args.lifetime
        else RESULT.with_name("quote-reuse-compact.json")
        if args.compact
        else RESULT
    )
    data = (
        json.loads(target.read_bytes())
        if args.offline
        else lifetime()
        if args.lifetime
        else run(args.compact)
    )
    from .quote_reuse_audit import audit, audit_lifetime

    summary = audit_lifetime(data) if args.lifetime else audit(data, args.compact)
    print(json.dumps(summary, sort_keys=True))
    encoded = json.dumps(data, separators=(",", ":"), sort_keys=True) + "\n"
    if args.measure:
        with target.open("x") as file:
            file.write(encoded)
    if encoded != target.read_text():
        raise ValueError("Measurements differ")


if __name__ == "__main__":
    main()
