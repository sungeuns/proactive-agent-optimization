"""Run a real WooCommerce Action webhook, a loopback handoff and seven isolated screens."""

import argparse
import http.client
import json
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from tools import retime as r
from tools import retime_kit as kit
from tools.cutoff_screen import Owner
from tools.sale_times import require

from . import agenda_live as old
from . import retime_store

now, wait, c, t = old.now, old.wait, old.c, old.t
MODES = ("html", "both", "front", "one", "move", "single", "grace")
REVISED = ("move", "single", "grace")
# First edit, final interval (None when cancelled), queue time (None = as soon as saved).
INITIAL = (16, 24)
CASES = {
    "blind": ((3, 11), (3, 11), None),
    "shift": ((6, 14), (6, 14), None),
    "prompt": ((3, 11), (3, 11), None),
    "lag": ((3, 11), (3, 11), 3),
    "stall": ((3, 11), (3, 11), 12),
    "undo": ((4, 12), INITIAL, None),
    "cancel": ((4, 12), None, None),
    "above": ((3, 11), (3, 11), None),
}
LATER = {f"edit{x}": x for x in (5, 7, 10, 13)}
ADDED = {k: ((x + 1, x + 9), (x + 1, x + 9), None) for k, x in LATER.items()}
EXTRA_RAW = kit.ROOT / "artifacts/retime-spread.json"
EXTRA = kit.ROOT / "results/retime-spread.json"
RAW = kit.ROOT / "artifacts/retime-latest.json"
REPORT = kit.ROOT / "results/retime-live.json"


def policy(epoch, m):
    return old.policy(epoch, m) | {
        "cadence": 4 if m == "front" else 8,
        "reads": 2 if m in ("one", "single") else 3,
    }


@contextmanager
def bridge(folder, key, *, verify=r.verify, endpoint="/earlier"):
    """Replay the exact native body and signature over TLS. No external destination."""
    folder.mkdir(mode=0o700)
    ctx, _ = t.lab.tls(folder)
    seen = []

    class Receiver(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            require(
                self.path == endpoint and self.headers["Host"] == "offerwatch.invalid"
            )
            size = int(self.headers["Content-Length"])
            require(0 < size <= 512)
            raw = self.rfile.read(size)
            (signature,) = self.headers.get_all("X-WC-Webhook-Signature")
            msg = verify(r.credential(key), raw, signature)
            seen.append((now(), msg, {"body": raw.decode(), "signature": signature}))
            self.send_response(204)
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1", 0), Receiver) as server:
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        client = ssl.create_default_context(cafile=folder / "cert.pem")

        def post(packet):
            conn = http.client.HTTPConnection("offerwatch.invalid", timeout=4)
            raw = packet["body"].encode()
            with socket.create_connection(
                ("127.0.0.1", server.server_port), timeout=4
            ) as sock:
                conn.sock = client.wrap_socket(sock, server_hostname=conn.host)
                try:
                    conn.request(
                        "POST",
                        endpoint,
                        raw,
                        {
                            "Content-Type": "application/json",
                            "X-WC-Webhook-Signature": packet["signature"],
                        },
                    )
                    require(conn.getresponse().status == 204 and len(seen) == 1)
                finally:
                    conn.close()
            when, msg, wire = seen.pop()
            require(wire == packet)
            return {
                "received": when,
                "verified": msg,
                "bytes": len(raw),
                "status": 204,
            }, wire

        try:
            yield post
        finally:
            server.shutdown()
            thread.join(5)


def invoke(m, home, action, key, routes, payload=None):
    extra = []
    if action == "begin":
        extra = ["--guest-cart", "--recheck", "--activations"]
        if m in REVISED:
            extra += ["--corrections", "--store-key", key]
            if m == "single":
                extra.append("--last-read")
            if m == "grace":
                extra.append("--grace")
    elif action == "receive":
        extra = ["--store-key", key]
    elif action == "tick":
        extra = ["--lab", *map(str, routes)]
    program = kit.ZIP if m in REVISED else old.kit.ZIP
    return json.loads(
        subprocess.check_output(
            [sys.executable, "-I", "-B", program, action, home, *extra],
            input=c.compact(payload),
            timeout=12,
        )
    )


def trial(case, order, folder, key, shop, post, public, html, private, pool, screens):
    call, change, _, deliver = shop
    edit, actual, drain = (CASES | ADDED)[case]
    price = 97501 if case == "above" else 97500
    epoch = (now() // 1000 + 4) * 1000

    def at(sec):
        return epoch + sec * 1000

    def timed(fn, *args, **kwargs):
        start = now()
        result = fn(*args, **kwargs)
        return {"before": start, "completed": now(), "result": result}

    def save(interval):
        if not interval:
            return timed(change)
        return timed(change, *(at(x) // 1000 for x in interval), unit=price)

    lanes = {m: {"checks": []} for m in order}
    rec = {
        "epoch": epoch,
        "lanes": lanes,
        "first": save(INITIAL),
        "initial": timed(call, "cart:11"),
    }
    owners = {}
    for m, screen in zip(order, screens, strict=True):
        lane = lanes[m]

        def send(alert, duration, lane=lane, screen=screen):
            require(alert["total"] == 100000 and alert["sku"] == "LEAD-B")
            lane["sent"] = now()
            return screen.send("clock_exact", timeout=duration)

        def close(ident, lane=lane, screen=screen):
            screen.close(ident)
            lane["closed"] = now()

        owners[m] = Owner(send, close)

    marks = [[] for _ in order]
    stop = threading.Event()
    edited, activated = threading.Event(), threading.Event()
    wire = None

    def observe():
        wall, mono = now(), t.lab.x.ms()
        while not stop.is_set():
            t.lab.observe(screens, marks, epoch)
            time.sleep(0.018)
        t.lab.check_drift(wall, mono)

    def timer():
        while not stop.is_set():
            for owner in owners.values():
                owner.poll()
            time.sleep(0.01)

    def lane_run(m):
        lane, home = lanes[m], folder / (case + m)
        plan = policy(epoch, m)

        def command(action, payload=None):
            return invoke(m, home, action, key, public + private, payload)

        def manual():
            routes = iter([html, private])
            return old.agent.tick(
                home,
                lambda origin: c.HTTPS(origin, next(routes)),
                reader=lambda fetch, p: old.price_block(
                    fetch("/html/11", html=True)[0].decode()
                ),
            )

        require(now() < epoch)
        wait(epoch)
        lane["begin"] = (
            old.agent.begin(home, plan) if m == "html" else command("begin", plan)
        )
        for step in range(plan["reads"]):
            if step:
                due = lane["checks"][-1]["next"]
                if due is None:
                    break
                while now() < due and m != "html":
                    ready = []
                    if m in REVISED and "receive" not in lane and edited.is_set():
                        ready.append((rec["webhook"]["completed"], "receive", wire))
                    if "wake" not in lane and activated.is_set():
                        (notice,) = rec["start"]["result"]["signals"]
                        ready.append(
                            (
                                rec["start"]["completed"],
                                "wake",
                                notice | {"origin": c.LAB},
                            )
                        )
                    if ready:
                        _, action, payload = min(ready)
                        lane[action] = timed(command, action, payload)
                        due = lane[action]["result"]["next"]
                    else:
                        time.sleep(0.005)
                wait(due)
            result = manual() if m == "html" else command("tick")
            lane["checks"].append(result)
            require(owners[m].deliver(result) == bool(result["alerts"]))
            if result["alerts"]:
                break

    def webhook():
        nonlocal wire
        start = now()
        out = deliver()
        done = now()
        require(out["queued"] == 1)
        (packet,) = out["packets"]
        info, wire = post(packet)
        rec["webhook"] = {"before": start, "drained": done, "completed": now(), **info}
        edited.set()

    sampler = pool.submit(observe)
    timers = pool.submit(timer)
    tasks = [pool.submit(lane_run, m) for m in order]
    try:
        wait(at(LATER.get(case, 2)))
        rec["edit"] = save(edit)
        if drain is None:
            webhook()
        if actual != edit:
            wait(at(3))
            rec["revert"] = save(actual)
        if actual:
            wait(at(actual[0]) + 80)
            if case == "prompt":
                rec["start"] = timed(change, job="start")
                activated.set()
            if case == "lag":
                webhook()
            rec["active"] = timed(call, "cart:11")
            wait(at(actual[1] - 2))
            rec["last"] = timed(call, "cart:11")
            if case != "prompt":
                wait(at(actual[1] + 1) + 80)
                if case == "stall":
                    webhook()
                rec["start"] = timed(change, job="start")
            else:
                wait(at(actual[1]) + 80)
            rec["end"] = timed(change, job="end")
            wait(at(actual[1] + 1) + 200)
        else:
            wait(at(6))
        rec["after"] = timed(call, "cart:11")
        for task in tasks:
            task.result(timeout=30)
        rec["finish"] = now()
        wait(now() + 350)
    finally:
        stop.set()
        sampler.result(timeout=3)
        timers.result(timeout=3)
        for owner in owners.values():
            owner.stop()
    for m, series in zip(order, marks, strict=True):
        lanes[m]["frames"] = t.lab.encode(series)
    return rec


def measure(spread=False):
    for package in (kit, old.kit):
        require(package.ZIP.read_bytes() == package.package())
    x = t.lab.x
    x.PANEL["clock_exact"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,000원")
    x.PANEL["clock_wrong"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,001원")
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")))
        secret = secrets.token_hex(32)
        key = folder / "shop.json"
        with key.open("xb") as f:
            key.chmod(0o600)
            f.write(c.compact({"origin": c.LAB, "secret": secret}))
        shop = stack.enter_context(retime_store.store(secret))
        call, change, read, deliver = shop
        change()
        post = stack.enter_context(bridge(folder / "relay", key))
        port, ca = stack.enter_context(old.agenda_store.live.guard.server(folder, call))
        public = stack.enter_context(old.next_bridge.server(folder / "public", read))
        html = stack.enter_context(old.markup(folder / "html", read))
        pool = stack.enter_context(ThreadPoolExecutor(12))
        screens = [stack.enter_context(x.desktop()) for m in MODES]
        list(pool.map(lambda s: s.calibrate(prefix="clock_"), screens))
        data = {
            "kit": t.b.base.digest(kit.package()),
            "cases": {},
            "calibration": [{v: k for k, v in s.templates.items()} for s in screens],
        }
        for i, case in enumerate(ADDED if spread else CASES):
            change()
            require(not deliver()["queued"])
            rec = trial(
                case,
                MODES[i:] + MODES[:i],
                folder,
                key,
                shop,
                post,
                public.lab,
                html,
                (int(port), ca),
                pool,
                screens,
            )
            data["cases"][case] = rec
            print(
                case,
                {
                    m: [v.get("receive", {}).get("result", {}).get("state"), z["state"]]
                    for m, v in rec["lanes"].items()
                    for z in v["checks"][-1:]
                },
                flush=True,
            )
            raw = c.compact(data)
            require(secret.encode() not in raw and b'"signature"' not in raw)
            (EXTRA_RAW if spread else RAW).write_bytes(raw + b"\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--spread", action="store_true")
    measure(cli.parse_args().spread)
