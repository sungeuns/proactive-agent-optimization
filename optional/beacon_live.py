"""One approved WooCommerce receipt, five isolated desktops. Never use a real store."""

import hashlib
import sys
import tempfile
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from tools import beacon as client
from tools import swift, swift_kit
from tools.sale_times import require

from . import beacon_store, swift_faults, swift_live

wire = swift_live.wire
lab = wire.t.lab
x = lab.x
c, now, wait = wire.c, wire.now, wire.wait
MODES = client.MODES
CASES = {
    "steady": ("before", "none", False, False),
    "notified": ("before", "price", True, False),
    "rise": ("before", "price", False, False),
    "reset": ("before", "reset", False, False),
    "fee": ("before", "shipping", False, False),
    "same": ("before", "same", False, False),
    "back": ("before", "back", False, False),
    "unavailable": ("before", "none", False, True),
    "notice": ("during", "price", True, False),
    "late": ("during", "price", False, False),
    "ended": ("during", "reset", False, False),
    "dearer": ("during", "shipping", False, False),
    "stopped": ("during", "stop", False, False),
    "lost": ("during", "none", False, True),
    "missed": ("during", "price", False, True),
    "stock": ("before", "stock", False, False),
}
WINDOW = 3800
INTERVAL = 500
SLOTS = range(0, WINDOW, INTERVAL)


def path(name):
    require(name in CASES)
    return swift_live.RAW / ("beacon-" + name + ".json")


def render(mode, v):
    if mode == "text":
        return (
            f"<p>상품 변경 {v['product']}회 · 배송 변경 {v['shipping']}회</p>".encode()
        )
    return c.compact({"product": v["product"]} if mode == "product" else v)


@contextmanager
def monitor(folder, peek):
    ctx, _ = lab.tls(folder)
    down = threading.Event()
    reverse = {v: k for k, v in client.PATHS.items()}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            require(
                self.path in reverse and self.headers["Host"] == "offerwatch.invalid"
            )
            require(
                not any(
                    k in self.headers for k in ("Cookie", "Authorization", "Cart-Token")
                )
            )
            mode = reverse[self.path]
            status = 503 if down.is_set() else 200
            raw = b"" if status != 200 else render(mode, peek())
            self.send_response(status)
            self.send_header("Cache-Control", "no-store")
            self.send_header(
                "Content-Type", "text/html" if mode == "text" else "application/json"
            )
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as site:
        site.socket = ctx.wrap_socket(site.socket, server_side=True)
        thread = threading.Thread(target=site.serve_forever, daemon=True)
        thread.start()
        try:
            yield (site.server_port, str(folder / "cert.pem")), down
        finally:
            site.shutdown()
            thread.join(3)


def fetch_tag(net, m):
    import http.client
    import socket

    f = c.HTTPS(c.LAB, net)
    with socket.create_connection(("127.0.0.1", net[0]), timeout=1) as sock:
        conn = http.client.HTTPSConnection(f.host, context=f.ssl, timeout=1)
        try:
            conn.sock = f.ssl.wrap_socket(sock, server_hostname=f.host)
            conn.request("GET", client.PATHS[m], headers={"Cache-Control": "no-cache"})
            with conn.getresponse() as r:
                require(r.getheader("Cache-Control") == "no-store")
                require(
                    r.headers.get_content_type()
                    == ("text/html" if m == "text" else "application/json")
                )
                raw = r.read(129)
                require(r.status in (200, 503) and (r.status == 200) == bool(raw))
                return raw or None, r.status, len(raw)
        finally:
            conn.close()


def trial(
    name,
    home,
    policy,
    first,
    shop,
    net,
    down,
    screens,
    pool,
    *,
    follow=None,
    frozen=None,
):
    call, _, cmd, _, servers, peek = shop
    phase, change, push, outage = CASES[name]
    down.clear()
    t = int(time.time())

    def sale(unit=97500):
        r = cmd("sale", start=t, end=t + 20, unit=unit)
        require(r["price"] == unit and r["on_sale"] and r["updates"])
        return unit

    sale()
    if frozen is not None:
        frozen.update(peek())
    group = follow.MODES if follow else MODES
    index = list(CASES).index(name) % len(group)
    modes = group[index:] + group[:index]
    panels = dict(zip(modes, screens, strict=True))
    lanes = {m: {"polls": []} for m in modes}
    guards = {
        m: (follow.guard(policy, m) if follow else client.Receipt(policy, m))
        for m in modes
    }
    rec = {"start": t, "base": peek(), "first": first, "lanes": lanes}

    def read(m, slot):
        begin = now()
        if m == "html":
            f = c.HTTPS(c.LAB, servers["html"].lab)
            raw, _ = f("/html/11", html=True)
            sample = wire.lab.price_block(raw.decode())
            status, length = 200, len(raw)
            parsed = sample
        else:
            tag_mode = "both" if follow else m
            sample, status, length = fetch_tag(net, tag_mode)
            parsed = client.parse(tag_mode, sample) if sample else None
        lanes[m]["polls"].append([slot, begin, now(), status, length, parsed])
        return sample

    for m in modes:
        tagged = follow.TAGGED if follow else client.REVISIONS
        guards[m].start(read(m, -1) if m in tagged else None)
    result = swift.tick(home, lambda origin: c.HTTPS(origin, servers["cart"].lab))
    require(result["state"] == "checked" and peek() == rec["base"])
    rec["cart"] = result
    marks = [[] for _ in modes]
    stop = threading.Event()

    def mutate():
        rec["changing"] = now()
        if change == "price":
            rec["unit"] = sale(97501)
        elif change == "reset":
            r = cmd("reset")
            require(not r["on_sale"])
            rec["unit"] = r["price"]
        elif change == "shipping":
            call(("seller", "dearer"))
        elif change == "same":
            rec["unit"] = sale()
        elif change == "back":
            rec["temporary"] = sale(97501)
            rec["unit"] = sale()
        elif change == "stock":
            require(cmd("swift_stock")["available"] is False)
            rec["stock"] = False
        elif change == "stop":
            require(swift.stop(home)["state"] == "stopped")
        else:
            require(change == "none")
        rec["changed"] = now()
        if outage:
            down.set()
        if push:
            guards["push"].cancel("notice")
            if follow:
                guards["combined"].cancel("notice")
        if change == "stop":
            for g in guards.values():
                g.cancel("stop")
        rec["after"] = peek()

    if phase == "before":
        mutate()
    zero = now() + 180
    rec["zero"] = zero

    def sample():
        w, mono = now(), x.ms()
        while not stop.is_set():
            lab.observe(screens, marks, zero)
            time.sleep(0.015)
        lab.check_drift(w, mono)

    def watch(m):
        lane = lanes[m]
        gate = guards[m]

        def send(payload):
            require(payload["total"] == 100000 and payload["sku"] == "LEAD-B")
            lane["sent"] = now()
            return panels[m].send("beacon_exact", timeout=payload["timeout_ms"])

        def close(handle):
            panels[m].close(handle)
            lane["closed"] = now()

        for slot in SLOTS:
            wait(zero + slot)
            if gate.reason:
                break
            if follow and m in follow.PROBES:
                if not follow.check(gate, lane, servers, m, slot, result, read):
                    break
            elif m != "push" and not gate.check(result, read(m, slot)):
                break
            if slot == 0:
                gate.show(result, send, close)
                if m == "push":
                    break
        wait(zero + WINDOW)
        gate.cancel("limit")
        lane["reason"] = gate.reason

    observer = pool.submit(sample)
    tasks = [pool.submit(watch, m) for m in modes]
    try:
        if phase == "during":
            wait(zero + 530)
            mutate()
        for task in tasks:
            task.result(timeout=6)
        wait(zero + WINDOW + 180)
    finally:
        stop.set()
        observer.result(timeout=4)
        for g in guards.values():
            g.cancel("cleanup")
    for m, records in zip(modes, marks, strict=True):
        lanes[m]["frames"] = lab.encode(records)
    if change != "stop":
        swift.stop(home)
    if change != "stock":
        rec["truth"] = call("cart:11")
    require(rec["after"] == peek())
    rec["finish"] = now()
    if change == "shipping":
        call(("seller", "cheaper"))
    return rec


def measure(names, *, follow=None, stale=False):
    destination = follow.path if follow else path
    require(
        names
        and len(set(names)) == len(names)
        and not any(destination(k).exists() for k in names)
    )
    require("stock" not in names or names[-1] == "stock")
    archive = swift_faults.archive()
    x.PANEL["beacon_exact"] = (
        "OfferWatch  /  LEAD-B",
        "카트 확인 당시 배송비 포함 100,000원",
    )
    x.PANEL["beacon_wrong"] = (
        "OfferWatch  /  LEAD-B",
        "카트 확인 당시 배송비 포함 100,001원",
    )
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")))
        cart = folder / "cart.php"
        with zipfile.ZipFile(archive) as z:
            cart.write_bytes(z.read(swift_kit.PLUGIN))
            for n in z.namelist():
                if n.startswith("tools/") and n != "tools/__init__.py":
                    require(z.read(n) == (swift_kit.ROOT / n).read_bytes())
        shop = stack.enter_context(
            follow.shop(cart, folder)
            if follow
            else beacon_store.store(cart, folder, ("cart", "html"))
        )
        server = shop[4]["cart"]
        pool = stack.enter_context(ThreadPoolExecutor(8))
        screens = [stack.enter_context(x.desktop()) for m in MODES]
        list(pool.map(lambda s: s.calibrate(prefix="beacon_"), screens))
        frozen = {}
        net, down = stack.enter_context(
            monitor(folder, (lambda: dict(frozen)) if stale else shop[-1])
        )
        policy = wire.grant(now(), "save") | {
            "cadence": 3,
            "until": int(time.time()) + 360,
        }
        ready = {}
        for name in names:
            home = folder / name
            swift.begin(home, policy)
            first = swift.tick(home, lambda origin: c.HTTPS(origin, server.lab))
            require(first["state"] == "regular")
            ready[name] = first
        wait(max(r["next"] for r in ready.values()) + 100)
        print("Ready", len(names), flush=True)
        for name in names:
            row = trial(
                name,
                folder / name,
                policy,
                ready[name],
                shop,
                net,
                down,
                screens,
                pool,
                follow=follow,
                frozen=frozen if stale else None,
            )
            row.update(
                policy=policy,
                kit=swift_faults.SHA,
                controller=hashlib.sha256(
                    Path(client.__file__).read_bytes()
                ).hexdigest(),
                calibration=[{v: k for k, v in s.templates.items()} for s in screens],
            )
            if stale:
                row["frozen"] = dict(frozen)
            if follow:
                row["review"] = follow.digest()
            with destination(name).open("xb") as out:
                out.write(c.compact(row) + b"\n")
            print(
                name,
                [
                    (m, r["reason"], r["frames"]["states"])
                    for m, r in row["lanes"].items()
                ],
                flush=True,
            )


if __name__ == "__main__":
    measure(sys.argv[1:] or tuple(CASES))
