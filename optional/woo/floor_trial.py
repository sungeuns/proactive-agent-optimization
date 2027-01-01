"""Eight unpacked Chromium extensions. Temporary profiles, DBus, X, Woo and loopback."""

import argparse
import hashlib
import json
import os
import secrets
import select
import shutil
import subprocess
import threading
import time
from contextlib import ExitStack, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from optional.native_display import COMMANDS, desktop
from optional.native_trials import publish
from tools.zone_quote import plan

from .quote_http import Guest
from .quote_wire import lab, require

ROOT = lab.runtime.ROOT
EXT = ROOT / "examples/floor-extension"
RESULT = ROOT / "results/floor-browser.json"
STEP = ROOT / "artifacts/floor-pending.json"
MODES = ("first", "last", "html", "typed", "flex", "guard", "audit", "twice")
CASES = (
    ("early", True, False),
    ("late", False, True),
    ("both", True, True),
    ("none", False, False),
    ("layout", False, True),
    ("layout_early", True, False),
    ("incomplete", False, True),
    ("old_table", False, True),
    ("old_both", False, True),
    ("new_wrong", False, True),
    ("stop", False, True),
    ("restart", False, True),
    ("away", True, False),
    ("suspend", False, True),
)
SPAN = 2100
STEP_MS = 3400

STUB = """// Generated only in the private test profile.
const seller={
  async request(action,method="GET"){
    const url=ROOT+"/"+action;
    const reply=await fetch(url,{method,mode:"cors",cache:"no-store",credentials:"omit",
      referrerPolicy:"no-referrer",redirect:"error",signal:AbortSignal.timeout(2000)});
    if(!reply.ok)throw Error("lab transport");
    return reply.json();
  },
  async plan(mode,scenario){return {mode,scenario,...await this.request("schedule")}},
  async read(s,i){return this.request("read"+i)},
  async quote(s,i){return this.request("quote"+i,"POST")}
};
"""


def now():
    return time.time_ns() // 1000000


def wait(when):
    time.sleep(max(0, (when - now()) / 1000))


def document(label, i, mode, at, due):
    rev = i + 1
    if i == 1 and label in ("old_table", "old_both"):
        due = 105000
        rev = 1
    if i == 1 and label == "new_wrong":
        due = 105000
    head = {
        "sku": "UTC",
        "code": "save10",
        "start": at,
        "end": at + SPAN,
        "rev": rev if label == "old_both" else i + 1,
    }
    price = f"{due:,}원"
    text = "KR 최소 결제액 " + price
    if label.startswith("layout"):
        text = "한국 배송 기준 " + price + "부터"
    complete = label != "incomplete"
    if not complete:
        text = "최소 결제액 미확정"
    doc = f"<p>UTC · save10 · {rev}</p><p>{text}</p>"
    if mode in ("typed", "guard", "audit"):
        body = (
            lab.canonical(
                {"kr": due if complete else 0, "complete": complete, "rev": rev}
            )
            .decode()
            .strip()
        )
        doc += '<script type="application/json" id="minimum">' + body + "</script>"
    return {"head": head, "doc": doc}


class Shop:
    def __init__(self, fixture):
        self.ask, self.pid, self.port, self.key, self.metrics = fixture
        self.count = [0]
        self.lock = threading.Lock()
        self.paths = {}
        self.rows = []
        self.errors = []

    def set(self, free):
        self.ask("zones", op="set", country="KR", before_coupon=free)
        snap = self.ask("zones", op="read", id=self.pid)
        due = plan(snap, "KR", "required", 10000, 100000)["estimated_krw"]["coupon"]
        require(due == (90000 if free else 105000), "Shipping mismatch")
        return due

    def reference(self, free):
        ref = self.ask("rest", id=self.pid, coupon="save10", **lab.address("KR"))
        lab.check(
            ref,
            100000,
            {"minimum": 100000, "fee": 15000, "before_coupon": free},
            "save10",
        )
        return ref["total"]

    def serve(self, mode, path):
        if path == "schedule":
            return {"at": self.at, "span": SPAN}
        i = int(path[-1])
        start = now()
        t = self.at[i]
        require(t <= start < t + SPAN and self.index == i, "Read outside current sale")
        record = {"mode": mode, "phase": i, "start": start - t}
        if path.startswith("read"):
            reply = document(self.label, i, mode, t, self.due)
            record.update(op="public", length=len(lab.canonical(reply)))
        else:
            with self.lock:
                g = Guest(self.port, self.key, self.pid, self.metrics, self.count)
                cart = g.preview("quote", "KR", "save10")
                require(
                    cart["total"] == self.due and cart["coupon_applied"],
                    "Unconfirmed quote",
                )
                reply = {
                    k: cart[k]
                    for k in (
                        "sku",
                        "count",
                        "currency",
                        "tax",
                        "total",
                        "shipping",
                        "discount",
                    )
                }
                reply.update(
                    code="save10",
                    rev=document(self.label, i, mode, t, self.due)["head"]["rev"],
                )
                e = g.trace[0]
                record.update(
                    op="private",
                    due=cart["total"],
                    http=sum(
                        e[k] for k in ("send_head", "send_body", "get_head", "get_body")
                    ),
                    callbacks=e["callbacks"],
                )
        record["end"] = now() - t
        self.rows.append(record)
        return reply


@contextmanager
def site(shop):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            p, _, action = self.path.rpartition("/")
            if (
                p not in shop.paths
                or self.client_address[0] != "127.0.0.1"
                or self.headers.get("Host") != self.server.origin.split("//")[1]
                or self.headers.get("Cookie")
                or self.headers.get("Authorization")
                or self.headers.get("Content-Length", "0") != "0"
                or self.headers.get("Transfer-Encoding")
                or action
                not in (
                    ("read0", "read1", "schedule")
                    if self.command == "GET"
                    else ("quote0", "quote1")
                )
            ):
                self.send_error(404)
                return
            mode, origin = shop.paths[p]
            if self.headers.get("Origin") != origin:
                shop.errors.append("Origin mismatch")
                self.send_error(403)
                return
            try:
                body = lab.canonical(shop.serve(mode, action))
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except Exception as exc:  # noqa: BLE001 - report without recording private requests
                shop.errors.append(type(exc).__name__)
                self.send_error(500)

        do_POST = do_GET

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.origin = "http://127.0.0.1:" + str(server.server_port)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.origin
        finally:
            server.shutdown()
            thread.join()


def copy(shop, origin, screen, mode):
    path = Path(screen.env["HOME"]) / "ext"
    shutil.copytree(EXT, path)
    url = "/" + secrets.token_hex(20)
    digest = hashlib.sha256(str(path).encode()).hexdigest()[:32]
    identity = "".join(chr(97 + int(n, 16)) for n in digest)
    shop.paths[url] = (mode, "chrome-extension://" + identity)
    file = path / "manifest.json"
    file.write_text(
        file.read_text().replace("connect-src data:", "connect-src data: " + origin)
    )
    (path / "seller.js").write_text(
        "const ROOT=" + json.dumps(origin + url) + ";\n" + STUB
    )
    return {"mode": mode, "env": screen.env}


@contextmanager
def chrome(lanes, *, companion=False):
    env = {
        "HOME": os.environ["HOME"],
        "PATH": os.environ["PATH"],
        "NODE_PATH": os.environ["NODE_PATH"],
    }
    proc = subprocess.Popen(
        [
            "node",
            ROOT
            / "optional"
            / ("closed_browser.cjs" if companion else "floor_browser.cjs"),
        ],
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )

    def command(op):
        payload = {"op": op}
        if op == "init":
            payload["lanes"] = lanes
        proc.stdin.write(json.dumps(payload) + "\n")
        proc.stdin.flush()
        if not select.select([proc.stdout], [], [], 30)[0]:
            raise TimeoutError("No browser reply for " + op)
        line = proc.stdout.readline()
        require(bool(line), "Local browser closed")
        return json.loads(line)

    try:
        yield command
    finally:
        if proc.poll() is None:
            proc.stdin.close()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=8)
        proc.stdout.close()


class Views:
    def __init__(self, screens):
        self.screens = screens
        self.templates = {k: {} for k in MODES}

    def capture(self, epoch):
        self.stop = threading.Event()
        self.rows = {k: [] for k in MODES}
        self.error = None

        def observe():
            try:
                while not self.stop.is_set():
                    for k, screen in self.screens.items():
                        h = screen.snapshot()
                        count = int(screen.properties.Get(COMMANDS, "displayedLength"))
                        self.rows[k].append([now() - epoch, count, h])
                    self.stop.wait(0.023)
            except Exception as ex:  # noqa: BLE001 - re-raised in the controller
                self.error = ex

        self.thread = threading.Thread(target=observe)
        self.thread.start()

    def finish(self):
        self.stop.set()
        self.thread.join()
        if self.error:
            raise self.error
        return self.rows


def measure(smoke=False, repeat=False, resume=False):
    result = RESULT if not repeat else RESULT.with_name("floor-repeat.json")
    require(not result.exists() or smoke, "Existing trial")
    rows = []
    if resume:
        from optional.floor_evidence import check_lane

        rows = json.loads(STEP.read_bytes())
        require(len(rows) == 11, "Expected interrupt after revocation")
        for row, (label, early, late) in zip(rows, CASES[:11], strict=True):
            require(row["case"] == label, "Wrong checkpoint")
            for mode in MODES:
                check_lane(row, label, mode, (early, late))
    resumed = len(rows)
    previous = sum(e["op"] == "private" for r in rows for e in r["requests"])
    with ExitStack() as stack:
        fixture = stack.enter_context(lab.fixture(quote_lab=True))
        shop = Shop(fixture)
        origin = stack.enter_context(site(shop))
        screens = {k: stack.enter_context(desktop()) for k in MODES}
        views = Views(screens)
        order = list(MODES)
        if repeat:
            order.reverse()
        lanes = [copy(shop, origin, screens[k], k) for k in order]
        command = stack.enter_context(chrome(lanes))

        def ask(action):
            res = command(action)
            return dict(zip(order, res, strict=True)) if isinstance(res, list) else res

        versions = ask("init")
        print("private", versions, flush=True)
        shop.set(False)
        warm = Guest(shop.port, shop.key, shop.pid, shop.metrics, shop.count).preview(
            "quote", "KR", "save10"
        )
        require(warm["total"] == 105000, "Unexpected initial price")
        time.sleep(0.6)
        blank = {k: s.stable() for k, s in screens.items()}
        ask("calibrate")
        time.sleep(0.4)
        exact = {k: s.stable(blank[k]) for k, s in screens.items()}
        if smoke:
            screens["first"].capture("/tmp/ow47-ready.png")
        ask("hide")
        time.sleep(0.5)
        require(
            all(s.stable(exact[k]) == blank[k] for k, s in screens.items()),
            "Calibration did not clear",
        )
        print("calibrated", len(set(exact.values())), flush=True)
        for index, (label, early, late) in enumerate(CASES):
            if index < resumed:
                continue
            if smoke and label not in ("late", "layout"):
                continue
            require(shop.set(False) == shop.reference(False), "Initial sale")
            shop.label = label
            shop.rows = []
            shop.index = -1
            t = now() + ({"restart": 16000, "suspend": 38000}.get(label, 3000))
            shop.at = [t, t + STEP_MS + (14000 if label == "away" else 0)]
            arms = ask("arm")
            if smoke:
                print(arms["typed"], shop.errors, flush=True)
            require(
                all(
                    a["alarms"] == 2 and not a["notes"] and a["watch"]["at"] == shop.at
                    for a in arms.values()
                ),
                "Enrollment",
            )
            if label == "stop":
                ask("stop")
            require(
                all(all(tabs) for tabs in ask("tabs").values()),
                "An extension tab remained open",
            )
            if label in ("restart", "away"):
                ask("close")
                if label == "restart":
                    ask("open")
            phases = []
            for i, free in enumerate((early, late)):
                when = shop.at[i]
                wait(when - 870)
                begin = now()
                shop.due = shop.set(free)
                ref = shop.reference(free)
                require(ref == shop.due and now() < when, "Store readiness")
                shop.index = i
                ready = now()
                wait(when - 180)
                views.capture(when)
                wait(when + SPAN + 160)
                images = views.finish()
                shop.index = -1
                require(shop.reference(free) == ref, "Price drift")
                frames = {}
                for k, events in images.items():
                    mapping = {blank[k]: "off", exact[k]: "exact"}
                    frames[k] = [
                        [ms, count, mapping.get(h, "other")] for ms, count, h in events
                    ]
                phases.append(
                    {
                        "set": begin - when,
                        "ready": ready - when,
                        "due": ref,
                        "frames": frames,
                    }
                )
                if label == "away" and i == 0:
                    ask("open")
            readings = ask("inspect")
            require(not shop.errors, "Local server error")
            for v in readings.values():
                s = v["watch"]
                s["at"] = [x - t for x in s["at"]]
                if "clear" in s:
                    s["clear"] -= t
                for e in s["events"]:
                    if e:
                        for key in ["at", "request", "reply", "sent"]:
                            if key in e:
                                e[key] -= t
            print(
                label,
                [
                    (
                        k,
                        v["watch"]["status"],
                        sum(e[2] == "exact" for ph in phases for e in ph["frames"][k]),
                        sum(e[1] > 0 for ph in phases for e in ph["frames"][k]),
                    )
                    for k, v in readings.items()
                ],
                flush=True,
            )
            if smoke:
                print(readings["typed"], shop.rows[:2], flush=True)
            rows.append(
                {
                    "case": label,
                    "phases": phases,
                    "views": readings,
                    "requests": shop.rows,
                }
            )
            if not smoke:
                publish(STEP, lab.canonical(rows))
            if label != "stop":
                ask("stop")
        ask("quit")
        data = {
            "versions": shop.ask("versions"),
            "chromium": versions,
            "rows": rows,
            "orders": shop.ask("orders")["count"],
            "quotes": previous + shop.count[0] - 1,
            "resumed": resumed,
        }
    if not smoke:
        with result.open("xb") as f:
            f.write(lab.canonical(data))
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--measure", action="store_true")
    action.add_argument("--smoke", action="store_true")
    action.add_argument("--repeat", action="store_true")
    action.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    measure(args.smoke, args.repeat, args.resume)
