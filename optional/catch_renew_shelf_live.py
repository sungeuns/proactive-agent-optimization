"""Measure actual Chrome extension alarms, guest carts and isolated X11 pixels."""

import json
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import ExitStack, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_native_wire as native
from . import catch_renew_relabel as lab
from . import native_display as nd
from .catch_renew_quote_wire import encode, need, now

ROOT = Path("/lab")
OUTPUT = Path("/out")
MODES = {
    "price": ("current", "plain", 5),
    "single": ("history", "plain", 1),
    "three": ("history", "plain", 3),
    "five": ("history", "plain", 5),
    "short3": ("history", "brief", 3),
    "short5": ("history", "brief", 5),
    "peek": ("history", "first", 5),
}
CONFIG = (
    nd.CONFIG
    + """
[urgency_critical]
    background = "#103e35"
    foreground = "#ffffff"
    frame_color = "#8edcb7"
    timeout = 12s
"""
)
MARKET = """
const shelfShop={
 async rpc(op,body){
  const res=await fetch(ORIGIN+"/"+op,{method:"POST",body:JSON.stringify(body),cache:"no-store",credentials:"omit",redirect:"error",referrerPolicy:"no-referrer",signal:AbortSignal.timeout(8500)});
  if(!res.ok)throw Error("no response");
  return res.json();
 },
 plan(){return this.rpc("plan",null)},
 read(job,i){return this.rpc("read",i)},
 quote(job,i,ask){return this.rpc("quote",ask)},
 record(name,record){return this.rpc(name,record)}
};
chrome.runtime.onInstalled.addListener(()=>serial(()=>arm({})));
"""


def wait(when):
    time.sleep(max(0, (when - now()) / 1000))


class Trial:
    def __init__(self, fixture, modes, short):
        self.ask, ids, port, key, self.log = fixture
        self.verify = native.Verifier(ids, port, key)
        self.tokens = {c: secrets.token_hex(18) for c in modes}
        self.records = {c: [] for c in modes}
        self.reads = {c: [] for c in modes}
        self.lock = threading.Lock()
        self.data = []
        self.times = []
        self.short = short

    def action(self, mode, op, payload):
        start = now()
        source, style, limit = MODES[mode]
        if op == "plan":
            with self.lock:
                if not self.times:
                    self.times = (
                        [start + 9500] if self.short else [start + 43500, start + 61500]
                    )
            return 200, encode(
                {"times": self.times, "limit": limit, "source": source, "style": style}
            )
        if op in {"armed", "checked", "removed"}:
            self.records[mode].append([op, start, payload])
            return 200, b"true"
        if op == "read":
            current, observed, stamp = self.data[payload]
            need(self.times[payload] <= start < current[0][-1])
            self.reads[mode].append(["read", start, payload])
            body = []
            for (sku, unit, on, _, end), obs in zip(current, observed, strict=True):
                need(sku == obs[0] and on)
                pair = (
                    [None, None]
                    if source == "current"
                    else [0, 0]
                    if obs[2]
                    else [stamp, obs[1]]
                )
                body.append([sku, unit, end, *pair])
            return 200, encode(body)
        need(op == "quote")
        with self.lock:
            status, raw = self.verify.quote(encode(payload))
            self.reads[mode].append(
                ["quote", start, now(), payload[1], status, json.loads(raw)[3:7]]
            )
            return status, raw

    def phase(self, i, op):
        self.ask("wake", op=op, round=i)
        return self.ask("wake", op="inspect", round=i)


@contextmanager
def origin(shop):
    paths = {v: k for k, v in shop.tokens.items()}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            blank, key, op = self.path.split("/")
            n = int(self.headers["Content-Length"])
            need(
                not blank
                and key in paths
                and self.client_address[0] == "127.0.0.1"
                and self.headers["Host"] == self.server.addr
                and not self.headers["Cookie"]
                and not self.headers["Authorization"]
                and 0 < n <= 4096
            )
            status, raw = shop.action(paths[key], op, json.loads(self.rfile.read(n)))
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as s:
        s.addr = f"127.0.0.1:{s.server_port}"
        t = threading.Thread(target=s.serve_forever)
        t.start()
        try:
            yield "http://" + s.addr
        finally:
            s.shutdown()
            t.join()


@contextmanager
def launch(screen, base, token):
    home = Path(screen.env["HOME"])
    ext = home / "ext"
    shutil.copytree(ROOT / "examples/renew-shelf", ext)
    shutil.copyfile(
        ROOT / "tools/offerwatch_renew_wake.js", ext / "offerwatch_renew_wake.js"
    )
    (ext / "seller.js").write_text(
        "const ORIGIN=" + json.dumps(base + "/" + token) + ";\n" + MARKET
    )
    p = ext / "manifest.json"
    manifest = json.loads(p.read_bytes())
    manifest["host_permissions"] = ["http://127.0.0.1/*"]
    policy = manifest["content_security_policy"]
    policy["extension_pages"] = policy["extension_pages"].replace(
        "connect-src data:", "connect-src data: " + base
    )
    p.write_text(json.dumps(manifest))
    cmd = [
        "/chrome/chrome",
        "--no-sandbox",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-networking",
        "--disable-gpu",
        "--disable-dev-shm-usage",
        "--password-store=basic",
        "--window-position=650,210",
        "--window-size=800,590",
        "--user-data-dir=" + str(home / "profile"),
        "--disable-extensions-except=" + str(ext),
        "--load-extension=" + str(ext),
        "about:blank",
    ]
    with (
        (home / "diag").open("wb") as out,
        subprocess.Popen(
            cmd,
            env=screen.env,
            cwd=home,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=out,
        ) as app,
    ):
        try:
            yield app
        finally:
            if app.poll() is None:
                app.terminate()
                try:
                    app.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    app.kill()
                    app.wait()


def content(mode, items):
    style = MODES[mode][1]
    plain = [f"{sku} {amount}원" for sku, amount in items]
    if style == "first":
        return ["배송 포함 · 모의 재할인", plain[0] + f" 외 {len(items) - 1}개"]
    if style == "brief":
        parts = [f"{sku[3:]}/{amount}" for sku, amount in items]
        n = 2 if len(items) > 3 else 1
        return ["WX 배송포함₩ " + " ".join(parts[:n]), " ".join(parts[n:])]
    return [f"배송 포함 단품 {len(items)}개", " · ".join(plain)]


def stable(screen, other):
    last, since = None, now()
    deadline = since + 1200
    while now() < deadline:
        val = screen.snapshot()
        if val != last:
            last, since = val, now()
        if val != other and now() - since >= 24:
            return val
        time.sleep(0.004)
    raise RuntimeError("No stable reference")


def references(screen, mode, rows, blank):
    import dbus

    def draw(chosen):
        title, body = content(mode, chosen)
        n = screen.notify.Notify(
            "Chromium",
            dbus.UInt32(0),
            "",
            title,
            body,
            dbus.Array([], signature="s"),
            dbus.Dictionary({"urgency": dbus.Byte(2)}, signature="sv"),
            dbus.Int32(5000),
        )
        try:
            value = stable(screen, blank)
        finally:
            screen.close(n)
        need(stable(screen, value) == blank)
        return value

    items = [row[:2] for row in rows]
    base = draw(items)
    pairs = []
    for i, (sku, price) in enumerate(items):
        changed = items[:]
        changed[i] = [sku[:-1] + "9", price]
        one = draw(changed)
        changed[i] = [sku, price + 1]
        two = draw(changed)
        pairs.append([one, two])
    need(draw(items) == base)
    return {"text": content(mode, items), "expected": base, "altered": pairs}


def trace(screens, due, end, folder, index):
    blank = {m: s.snapshot() for m, s in screens.items()}
    traces = {m: [] for m in screens}
    while now() < end + 120:
        for m, s in screens.items():
            stamp = s.snapshot()
            t = now()
            seq = traces[m]
            if not seq or seq[-1][0] != stamp:
                seq.append([stamp, []])
            seq[-1][1].append(t - due)
            if (
                len(seq[-1][1]) == 12
                and stamp != blank[m]
                and not (folder / f"{index}-{m}.raw").exists()
            ):
                (folder / f"{index}-{m}.raw").write_bytes(s.pixels())
        time.sleep(0.029)
    return {m: {"blank": blank[m], "frames": traces[m]} for m in screens}


def run(width, folder, short=False):
    need(Path.cwd() == ROOT and width in (380, 560) and Path("/out").is_dir())
    modes = ["five", "short5"] if short else list(MODES)
    if width == 560:
        modes.reverse()
    folder.mkdir()
    with ExitStack() as stack:
        dest = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        lab.reassign(dest)
        stack.enter_context(patch.object(lab.trial.rt, "HERE", dest))
        shop = Trial(stack.enter_context(native.store()), modes, short)
        service = stack.enter_context(origin(shop))
        meta = {
            "width": width,
            "chrome": subprocess.check_output(
                ["/chrome/chrome", "--version"], text=True
            ).strip(),
            "versions": shop.ask("versions"),
            "before": shop.ask("orders")["count"],
            "cases": [],
        }
        stack.enter_context(
            patch.object(
                nd, "CONFIG", CONFIG.replace("width = 560", f"width = {width}")
            )
        )
        screens = {m: stack.enter_context(nd.desktop()) for m in modes}
        first = shop.phase(0, "reset")
        apps = {
            m: stack.enter_context(launch(s, service, shop.tokens[m]))
            for m, s in screens.items()
        }
        timeout = now() + 16000
        while not all(shop.records.values()):
            if now() > timeout:
                raise RuntimeError(
                    "Registration timeout "
                    + str({k: len(v) for k, v in shop.records.items()})
                )
            time.sleep(0.05)
        print(width, "armed", shop.times[0] - now(), flush=True)
        for i, due in enumerate(shop.times):
            previous = first if i == 0 else shop.phase(i, "reset")
            wait(due - 5800)
            observed = shop.phase(i, "normal")
            stamp = now()
            wait(due - 1800)
            current = shop.phase(i, "again")
            end = current[0][-1]
            shop.data.append((current, observed, stamp))
            ready = now()
            need(ready < due - 300)
            wait(due - 235)
            visual = trace(screens, due, end, folder, i)
            normal = shop.phase(i, "end")
            print(
                width,
                i,
                "at end",
                {
                    m: [
                        len(shop.reads[m]),
                        len(shop.records[m]),
                        len(visual[m]["frames"]),
                    ]
                    for m in modes
                },
                flush=True,
            )
            meta["cases"].append(
                {
                    "due": due,
                    "previous": previous,
                    "observed": observed,
                    "stamp": stamp,
                    "current": current,
                    "ready": ready,
                    "normal": normal,
                    "visual": visual,
                }
            )
        need(all(app.poll() is None for app in apps.values()))
        meta.update(
            records=shop.records, reads=shop.reads, after=shop.ask("orders")["count"]
        )
        metrics = (
            [json.loads(s) for s in shop.log.read_text().splitlines()]
            if shop.log.exists()
            else []
        )
        meta.update(
            php=len(metrics),
            codes=[r[7] for r in metrics],
            callbacks=sum(len(r[7]) for r in metrics),
            sessions=max((r[4] for r in metrics), default=0),
        )
        for i, b in enumerate(meta["cases"]):
            for m, s in screens.items():
                v = b["visual"][m]
                found = [
                    r["event"]
                    for op, _, r in shop.records[m]
                    if op == "checked" and r["phase"] == i
                ]
                if not found or not found[0]["items"]:
                    continue
                proof = references(s, m, found[0]["items"], v["blank"])
                v.update(proof)
                print(
                    width,
                    i,
                    m,
                    found[0]["newWorker"],
                    max(
                        (len(t) for h, t in v["frames"] if h == v["expected"]),
                        default=0,
                    ),
                    [int(all(y != v["expected"] for y in x)) for x in v["altered"]],
                    flush=True,
                )
    with (folder / "trial.json").open("xb") as f:
        f.write(encode(meta))
    return meta


if __name__ == "__main__":
    action = sys.argv[1]
    need(action in ("smoke", "primary", "repeat"))
    for value in [380] if action == "smoke" else [380, 560]:
        run(value, OUTPUT / (action + str(value)), action == "smoke")
