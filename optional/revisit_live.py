"""A private local TLS seller, real Woo carts, separate CLI processes and isolated screens."""

import argparse
import hashlib
import http.client
import json
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from pilot.display import grade
from tools import revisit_kit
from tools.sale_times import require

from . import native_display as x
from . import revisit_woo as shop
from .activation_live import observe
from .lead_inputs import now
from .native_trials import check_drift
from .pin_live import SITE, tls
from .woo.screen import decode, encode

OUT = x.ROOT / "results/revisit-live.json"
FIRST = OUT.with_name("revisit-live-first.json")
SECOND = OUT.with_name("revisit-live-second.json")
EARLIER = (
    "af97f98a999cfbc930c8939100258f737aa36d3cbb9cd762c1b04b2a62e0011e",
    "06c768a60c818938bb63f6dbac38b9e394a7b133283a6be95325c8c0112f6838",
)
ARMS = ("once", "json", "html", "cached", "direct")
STEPS = shop.PHASES + ("close",)
OPEN = ("shipping", "shipping_again")
IDENTITY = [11, "LEAD-B"]
COST = 100000
JS = """
const s=require('./tools/lead.js'),p=JSON.parse(require('fs').readFileSync(0,'utf8'));
const d=s.build(p,s.stamp(p.at));
console.log(JSON.stringify({record:d.record,...s.output(d,'drop')}));
"""


def compact(obj):
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def publish(snap, previous):
    data = {
        "shop": SITE,
        "mode": "record" if previous else "first",
        "current": snap["csv"],
        "approved": "\n".join(f"{i} LEAD-{chr(55 + i)}" for i in range(10, 15)),
        "at": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(snap["at"] + 32400)),
        "fee": str(snap["cost"]),
        "free": str(COST),
    }
    if previous:
        data["before"] = compact(previous["record"]).decode()
    return json.loads(
        subprocess.check_output(
            ["node", "-e", JS], input=compact(data), cwd=x.ROOT, timeout=10
        )
    )


@contextmanager
def seller(folder):
    server_ctx, _ = tls(folder)
    ctx = ssl.create_default_context(cafile=folder / "cert.pem")
    docs = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            kind = self.path.split(".")[-1]
            require(
                self.path == "/offerwatch-prices." + kind and kind in ("html", "json")
            )
            require(
                self.headers["Host"] == "offerwatch.invalid"
                and set(self.headers.keys()) == {"Host", "Accept-Encoding"}
            )
            body = docs[kind].encode()
            self.send_response(200)
            self.send_header(
                "Content-Type", "text/html" if kind == "html" else "application/json"
            )
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        server.socket = server_ctx.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def download(kind):
            with (
                socket.create_connection(
                    server.server_address, timeout=5
                ) as connection,
                ctx.wrap_socket(
                    connection, server_hostname="offerwatch.invalid"
                ) as stream,
            ):
                client = http.client.HTTPSConnection("offerwatch.invalid", context=ctx)
                client.sock = stream
                client.request("GET", "/offerwatch-prices." + kind)
                with client.getresponse() as reply:
                    require(reply.status == 200)
                    data = reply.read(65537)
                    require(data == docs[kind].encode())
                    return data

        try:
            yield docs, download
        finally:
            server.shutdown()
            thread.join(5)


def invoke(folder, arm, action, data=b""):
    flags = []
    if action == "start" and arm != "once":
        flags.append("--twice")
    if action in ("start", "plan") and arm == "direct":
        flags.append("--direct")
    return json.loads(
        subprocess.check_output(
            [sys.executable, "-I", "-B", revisit_kit.ZIP, action, folder / arm, *flags],
            input=data,
            timeout=10,
            cwd=folder,
        )
    )


def poll(folder, arm, screen, f, cache, download):
    kind = "html" if arm == "html" else "json"
    log = {"started": now(), "get": False, "bytes": 0}
    if arm == "direct":
        raw = b""
    elif arm == "cached" and cache:
        raw = cache[0]
    else:
        raw = download(kind)
        log.update(get=True, bytes=len(raw))
        if arm == "cached":
            cache.append(raw)
    log.update(received=now(), digest=digest(raw))
    batch = invoke(folder, arm, "plan", raw)
    require(
        batch["origin"] == SITE and batch["context"] == "KR-guest-one-no-coupon-KRW"
    )
    log.update(
        planned=now(),
        items=batch["items"],
        expires=batch["expires"],
        issued=batch["issued"],
        alerts=[],
    )
    if batch["items"]:
        require(batch["items"] == [IDENTITY])
        live = f("cart:11")
        stamp = now()
        require(live and live["sku"] == IDENTITY[1])
        row = [
            *IDENTITY,
            stamp,
            *[live[k] for k in ("unit", "shipping", "fee", "total")],
        ]
        private = {
            "token": batch["token"],
            "origin": SITE,
            "context": batch["context"],
            "quotes": [row],
        }
        reply = invoke(folder, arm, "confirm", compact(private))
        log.update(checked=stamp, cart=live, confirmed=now(), alerts=reply["alerts"])
        for item in reply["alerts"]:
            require(
                item["id"] == 11 and item["sku"] == "LEAD-B" and now() < item["expires"]
            )
            x.PANEL["revisit_observed"] = (
                "OfferWatch  /  " + item["sku"],
                f"배송비 포함  {item['total']:,}원",
            )
            log["sent"] = now()
            screen.send("revisit_observed", timeout=520)
            log["accepted"] = now()
    log["done"] = now()
    return log


def wait(stamp):
    time.sleep(max(0, stamp - now()) / 1000)


def measure(*, delayed=True):
    require(revisit_kit.ZIP.read_bytes() == revisit_kit.package())
    x.PANEL["revisit_exact"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,000원")
    x.PANEL["revisit_wrong"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,001원")
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")))
        docs, get = stack.enter_context(seller(folder))
        screens = [stack.enter_context(x.desktop()) for _ in ARMS]
        pool = stack.enter_context(ThreadPoolExecutor(len(ARMS)))
        list(pool.map(lambda s: s.calibrate(prefix="revisit_"), screens))
        f = stack.enter_context(shop.fixture())
        clock = now()
        grant = {
            "origin": SITE,
            "until": clock // 1000 + 900,
            "watch": [[*IDENTITY, COST]],
        }
        history = {
            "delayed": delayed,
            "grant": grant,
            "start": clock,
            "program": digest(revisit_kit.ZIP.read_bytes()),
            "screens": [{v: k for k, v in s.templates.items()} for s in screens],
            "registrations": {
                a: invoke(folder, a, "start", compact(grant)) for a in ARMS
            },
            "steps": [],
        }
        cache = []
        for n, name in enumerate(STEPS):
            print(name, flush=True)
            traces = [[] for _ in screens]
            stopped = threading.Event()
            epoch, steady = now(), x.ms()

            def watch(stopped=stopped, traces=traces, epoch=epoch):
                while not stopped.is_set():
                    observe(screens, traces, epoch)
                    stopped.wait(0.022)

            worker = pool.submit(watch)
            try:
                wait(epoch + 160)
                changed = now()
                snap = f(name)
                start = now()
                if name != "fee":
                    docs.update(publish(snap, docs))
                ready = now()
                runs = []
                for rep in range(2 if name in OPEN else 1):
                    if name in OPEN:
                        wait(start + (23000 if delayed else 0) + rep * 30000)
                    logs = {}
                    for j in range(len(ARMS)):
                        i = (n + j + rep) % len(ARMS)
                        arm = ARMS[i]
                        logs[arm] = poll(folder, arm, screens[i], f, cache, get)
                    runs.append(logs)
                wait(max(now() + 860, start + (60000 if name in OPEN else 2000)))
                final = f("cart:11")
                end = now()
                require(final == snap["items"]["11"])
                wait(end + 165)
            finally:
                stopped.set()
                worker.result()
            check_drift(epoch, steady)
            step = {
                "name": name,
                "epoch": epoch,
                "change": changed,
                "start": start,
                "snapshot": snap,
                "ready": ready,
                "runs": runs,
                "final": final,
                "end": end,
                "samples": [encode(t) for t in traces],
            }
            history["steps"].append(step)
            print(
                name,
                final["total"],
                [a for a, v in runs[0].items() if v["alerts"]],
                end - start,
            )
            (x.ROOT / "artifacts/revisit-progress.json").write_bytes(compact(history))
        history["stop"] = {a: invoke(folder, a, "stop") for a in ARMS}
    history["orders"] = 0
    (OUT if delayed else FIRST).write_bytes(compact(history) + b"\n")
    return history


def verify(history, *, delayed=True, second=False):
    require(history.get("delayed", False) is delayed)
    require(history["orders"] == 0 and len(history["steps"]) == len(STEPS))
    require(
        history["grant"]
        == {
            "origin": SITE,
            "until": history["start"] // 1000 + 900,
            "watch": [[*IDENTITY, COST]],
        }
    )
    expected_program = (
        EARLIER[1]
        if second
        else digest(revisit_kit.package())
        if delayed
        else EARLIER[0]
    )
    require(
        history["program"] == expected_program and len(history["screens"]) == len(ARMS)
    )
    for screen in history["screens"]:
        require(
            set(screen) == {"blank", "wrong", "exact"}
            and len(set(screen.values())) == 3
        )
        require(all(len(fingerprint) == 64 for fingerprint in screen.values()))
    docs = {}
    initial = b""
    sides = dict.fromkeys(ARMS)
    used = dict.fromkeys(ARMS, 0)
    result = {}
    for arm in ARMS:
        require(
            history["registrations"][arm]
            == {
                "registered": 1,
                "limit": 1 if arm == "once" else 2,
                "direct": arm == "direct",
            }
        )
        require(history["stop"][arm] == {"stopped": True})
        result[arm] = {
            "hits": 0,
            "miss": 0,
            "unknown": 0,
            **dict.fromkeys(
                ("incorrect", "early", "late", "duplicate", "unauthorized"), 0
            ),
            "quiet": 0,
            "gets": 0,
            "bytes": 0,
            "carts": 0,
            "lags": [],
            "remaining": [],
            "steps": [],
        }
    last = history["start"]
    for n, (name, s) in enumerate(zip(STEPS, history["steps"], strict=True)):
        snap = s["snapshot"]
        epoch, start, ready, end = (s[k] for k in ("epoch", "start", "ready", "end"))
        require(
            s["name"] == name and last <= epoch < s["change"] <= start <= ready < end
        )
        require(
            s["change"] // 1000 <= snap["at"] <= start // 1000
            and end < history["grant"]["until"] * 1000
        )
        require(end - start >= (60000 if name in OPEN else 2000))
        require(snap["cost"] == (2500 if name in (*OPEN, "fee") else 4000))
        truth = shop.catalog("before" if name == "close" else name, snap)
        if name == "fee":
            for row in truth.values():
                row["fee"] = 2200
                row["total"] += 2200
        else:
            docs.update(publish(snap, docs))
        if not n:
            initial = docs["json"].encode()
        require(truth == snap["items"] and s["final"] == truth["11"])
        total = truth["11"]["total"]
        require(
            total == (111000, 101500, 100000, 102200, 111000, 101500, 100000, 111000)[n]
        )
        require(len(s["runs"]) == (2 if name in OPEN else 1))
        last = ready
        point = {
            a: {"amount": total, "checks": 0, "state": "", "time": None} for a in ARMS
        }
        for rep, logs in enumerate(s["runs"]):
            require(set(logs) == set(ARMS))
            for j in range(len(ARMS)):
                arm = ARMS[(n + rep + j) % len(ARMS)]
                r = logs[arm]
                a = result[arm]
                require(
                    last
                    <= r["started"]
                    <= r["received"]
                    <= r["issued"]
                    <= r["planned"]
                    <= r["done"]
                    < end
                )
                if name in OPEN:
                    require(
                        r["started"] >= start + rep * 30000 + (23000 if delayed else 0)
                    )
                last = r["done"]
                raw = (
                    b""
                    if arm == "direct"
                    else initial
                    if arm == "cached"
                    else docs["html" if arm == "html" else "json"].encode()
                )
                should_get = arm != "direct" and (arm != "cached" or n == 0)
                require(r["get"] is should_get and r["digest"] == digest(raw))
                require(r["bytes"] == (len(raw) if should_get else 0))
                a["gets"] += int(should_get)
                a["bytes"] += r["bytes"]
                limit = 1 if arm == "once" else 2
                implied = name in (*OPEN, "fee") and arm != "cached"
                expected = used[arm] < limit and (
                    arm == "direct" or sides[arm] != implied
                )
                require(r["items"] == ([IDENTITY] if expected else []))
                require(r["expires"] == r["issued"] + 30000)
                alert = False
                if expected:
                    require(
                        r["planned"]
                        <= r["checked"]
                        <= r["confirmed"]
                        <= last
                        < r["expires"]
                    )
                    require(r["cart"] == s["final"])
                    a["carts"] += 1
                    point[arm]["checks"] += 1
                    alert = sides[arm] is False and total <= COST
                    sides[arm] = total <= COST
                else:
                    require(not set(r).intersection({"cart", "confirmed", "checked"}))
                if alert:
                    used[arm] += 1
                    require(
                        r["alerts"]
                        == [
                            {
                                "id": 11,
                                "sku": "LEAD-B",
                                "total": total,
                                "number": used[arm],
                                "expires": r["expires"],
                                "checked": r["checked"],
                            }
                        ]
                    )
                    require(r["confirmed"] <= r["sent"] <= r["accepted"] <= last)
                else:
                    require(not r["alerts"] and "sent" not in r and "accepted" not in r)
        for arm, trace in zip(ARMS, s["samples"], strict=True):
            a = result[arm]
            eligible = name in OPEN and (arm != "once" or name == "shipping")
            score = grade(
                samples=decode(trace),
                start=start - epoch,
                end=end - epoch,
                eligible=eligible,
                max_gap=100,
            )
            state = score["outcome"]
            if state in ("hit", "ambiguous", "quiet", "miss") and (
                score["flags"] or not score["coverage"]
            ):
                state = "unknown"
            if state == "ambiguous":
                state = "unknown"
            point[arm]["state"] = state
            if state == "hit":
                at = epoch + score["brackets"][0]["by"]
                require(s["runs"][0][arm]["sent"] <= at < end)
                a["lags"].append(at - start)
                a["remaining"].append(end - at)
                point[arm]["time"] = at - start
            elif state == "quiet":
                require(not any(r[arm]["alerts"] for r in s["runs"]))
            a["hits" if state == "hit" else state] += 1
            a["steps"].append(point[arm])
        last = end
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    cli.add_argument("--first", action="store_true")
    cli.add_argument("--second", action="store_true")
    flags = cli.parse_args()
    if flags.measure and (flags.first or flags.second):
        cli.error("Use the current release to measure. Earlier runs are read-only.")
    archived = FIRST if flags.first else SECOND if flags.second else OUT
    data = (
        measure(delayed=not flags.first)
        if flags.measure
        else json.loads(archived.read_bytes())
    )
    for arm, scores in verify(
        data, delayed=not flags.first, second=flags.second
    ).items():
        print(arm, {k: v for k, v in scores.items() if k != "steps"})
