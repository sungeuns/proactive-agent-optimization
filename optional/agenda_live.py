"""Actual scheduled jobs, matched public reads, one checkout and six independent displays."""

import json
import re
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from tools import agenda as agent
from tools import agenda_kit as kit
from tools.cutoff_screen import Owner
from tools.sale_times import require

from . import agenda_store, next_bridge

t = next_bridge.t
c, now, wait = t.c, t.now, t.wait
RAW = kit.ROOT / "artifacts/agenda-latest.json"
REPORT = kit.ROOT / "results/agenda-live.json"
MODES = ("html", "time", "plain", "agenda", "once", "job", "both")
CASES = {
    "short": ((4, 12), (4, 12), 4),
    "late": ((11, 20), (11, 20), 21),
    "delay": ((5, 13), (15, 23), 15),
    "early": ((16, 24), (3, 11), 3),
    "blind": ((16, 24), (3, 11), 12),
    "wide": ((4, 21), (4, 21), 4),
    "cancel": ((4, 12), None, None),
    "above": ((4, 12), (4, 12), 4),
}
TIME = re.compile(
    r' <time class="offerwatch-agenda" datetime="([0-9T:Z-]+)">Next price check \1</time>'
)


def price_block(raw):
    require(len(raw) <= 8192 and raw.count("offerwatch-agenda") <= 1)
    hint = TIME.search(raw)
    clean = TIME.sub("", raw)
    require("offerwatch-agenda" not in clean and "<!--" not in clean)
    sale, unit = t.plain({"html": clean})
    at = int(datetime.fromisoformat(hint[1]).timestamp()) if hint else None
    require(not sale or at is None)
    return {"unit": unit, "sale": sale, "check_at": at}


@contextmanager
def markup(folder, read):
    folder.mkdir()
    ctx, _ = t.lab.tls(folder)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            require(
                self.path in ("/html/11", "/time/11")
                and self.headers["Host"] == "offerwatch.invalid"
            )
            require(
                not any(
                    h in self.headers for h in ("Cookie", "Authorization", "Cart-Token")
                )
            )
            page = read()["html"]
            body = (TIME.sub("", page) if self.path == "/html/11" else page).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as site:
        site.socket = ctx.wrap_socket(site.socket, server_side=True)
        thread = threading.Thread(target=site.serve_forever, daemon=True)
        thread.start()
        try:
            yield site.server_port, str(folder / "cert.pem")
        finally:
            site.shutdown()
            thread.join(5)


def invoke(home, action, network, packet=None):
    flags = {
        "begin": ["--guest-cart", "--recheck"]
        + (["--activations"] if home.name.endswith("both") else []),
        "wake": [],
        "tick": ["--lab", *map(str, network)],
    }
    return json.loads(
        subprocess.check_output(
            [sys.executable, "-I", "-B", kit.ZIP, action, home, *flags[action]],
            input=c.compact(packet),
            timeout=12,
        )
    )


def policy(epoch, mode):
    return {
        "origin": c.LAB,
        "item": [11, "LEAD-B", 100000],
        "until": epoch // 1000 + 36,
        "reads": 2 if mode in ("once", "job") else 3,
        "cadence": 8,
        "budget": 1,
        "interval": 1,
        "shipping": 2500,
    }


def measure():
    require(kit.ZIP.read_bytes() == kit.package())
    x = t.lab.x
    x.PANEL["clock_exact"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,000원")
    x.PANEL["clock_wrong"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,001원")
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")))
        call, change, read = stack.enter_context(agenda_store.store())
        change()
        port, ca = stack.enter_context(agenda_store.live.guard.server(folder, call))
        public = stack.enter_context(next_bridge.server(folder / "public", read))
        html = stack.enter_context(markup(folder / "html", read))
        pool = stack.enter_context(ThreadPoolExecutor(12))
        screens = [stack.enter_context(x.desktop()) for m in MODES]
        list(pool.map(lambda s: s.calibrate(prefix="clock_"), screens))
        data = {
            "kit": t.b.base.digest(kit.package()),
            "cases": {},
            "calibration": [{v: k for k, v in s.templates.items()} for s in screens],
        }
        for i, case in enumerate(CASES):
            rec = trial(
                case,
                MODES[i:] + MODES[:i] if i < len(MODES) else MODES,
                folder,
                call,
                change,
                read,
                public.lab,
                html,
                (int(port), ca),
                pool,
                screens,
            )
            data["cases"][case] = rec
            print(
                case,
                {m: [r["state"] for r in v["checks"]] for m, v in rec["lanes"].items()},
                flush=True,
            )
            RAW.write_text(
                json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
            )
    return data


def trial(
    case, order, folder, call, change, read, public, html, private, pool, screens
):
    original, actual, worker = CASES[case]
    price = 97501 if case == "above" else 97500
    epoch = (now() // 1000 + 4) * 1000

    def at(sec):
        return epoch + sec * 1000

    def schedule(window):
        start = now()
        response = (
            change(*(at(k) // 1000 for k in window), unit=price) if window else change()
        )
        return {"before": start, "completed": now(), "result": response}

    lanes = {m: {"checks": []} for m in order}
    paths = {m: folder / (case + m) for m in order}
    rec = {"epoch": epoch, "lanes": lanes, "first": schedule(original)}
    rec["initial"] = call("cart:11")
    page = read(True)
    rec["preview"] = {
        "prices": page["prices"],
        "hint": page["extensions"][agent.FIELD],
        "html": read()["html"],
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

    marks = [[] for m in order]
    stop, signal = threading.Event(), threading.Event()

    def observe():
        wall, mono = now(), t.lab.x.ms()
        while not stop.is_set():
            t.lab.observe(screens, marks, epoch)
            time.sleep(0.018)
        t.lab.check_drift(wall, mono)

    def timer():
        while not stop.is_set():
            for own in owners.values():
                own.poll()
            time.sleep(0.01)

    def lane_run(m):
        def reader(fetch, p):
            if m in ("time", "html"):
                body, _ = fetch("/" + m + "/11", html=True)
                return price_block(body.decode())
            value = agent.public(fetch, p)
            if m in ("plain", "job"):
                value["check_at"] = None
            return value

        lane, home = lanes[m], paths[m]
        grant = policy(epoch, m)
        require(now() < epoch)
        network = public + private
        wait(epoch)
        if m in ("agenda", "both"):
            lane["begin"] = invoke(home, "begin", network, grant)
        else:
            lane["begin"] = agent.begin(home, grant)
        prior = None
        for i in range(grant["reads"]):
            if i:
                if m == "job":
                    require(signal.wait(32))
                    if not rec.get("start", {}).get("result", {}).get("updates"):
                        break
                else:
                    if prior is None:
                        break
                    if (
                        m == "both"
                        and "wake" not in lane
                        and signal.wait(max(0, prior - now()) / 1000)
                    ):
                        notices = (
                            rec.get("start", {}).get("result", {}).get("signals", [])
                        )
                        if notices:
                            (notice,) = notices
                            lane["wake"] = invoke(
                                home, "wake", network, notice | {"origin": c.LAB}
                            )
                            prior = lane["wake"]["next"]
                    wait(prior)
            if m in ("agenda", "both"):
                r = invoke(home, "tick", network)
            else:
                routes = iter([html if m in ("html", "time") else public, private])

                def planner(p, stamp, used, hint):
                    if m == "job" and used == 1:
                        return stamp + 1000
                    return agent.plan(p, stamp, used, hint)

                r = agent.tick(
                    home,
                    lambda origin, routes=routes: c.HTTPS(origin, next(routes)),
                    reader=reader,
                    planner=planner,
                )
            lane["checks"].append(r)
            prior = r["next"]
            require(owners[m].deliver(r) == bool(r["alerts"]))
            if r["alerts"]:
                break

    def job(edge):
        before = now()
        result = change(job=edge)
        return {"before": before, "completed": now(), "result": result}

    def truth():
        before = now()
        result = call("cart:11")
        return {"before": before, "completed": now(), "result": result}

    sampler = pool.submit(observe)
    timers = pool.submit(timer)
    tasks = [pool.submit(lane_run, m) for m in order]
    try:
        if actual != original:
            wait(at(2))
            rec["edit"] = schedule(actual)
        if actual:
            wait(at(actual[0]) + 100)
            if worker == actual[0]:
                rec["start"] = job("start")
                signal.set()
            rec["active"] = truth()
            wait(at(actual[1] - 2))
            rec["last"] = truth()
            wait(at(actual[1]) + 100)
            if worker != actual[0]:
                wait(at(worker) + 100)
                rec["start"] = job("start")
                signal.set()
            rec["end"] = job("end")
            wait(at(actual[1] + 1) + 150)
        else:
            signal.set()
            wait(at(6))
        rec["after"] = truth()
        for task in tasks:
            task.result(timeout=28)
        rec["finish"] = now()
        wait(now() + 350)
    finally:
        stop.set()
        signal.set()
        sampler.result(timeout=3)
        timers.result(timeout=3)
        for owner in owners.values():
            owner.stop()
    for m, series in zip(order, marks, strict=True):
        lanes[m]["frames"] = t.lab.encode(series)
    return rec


if __name__ == "__main__":
    measure()
