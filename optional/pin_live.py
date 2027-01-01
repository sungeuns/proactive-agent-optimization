"""Measure an unannounced public-price change from URL to Chromium via a local TLS relay."""

import argparse
import base64
import hashlib
import json
import os
import select
import ssl
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, unquote, urlsplit

from tools.sale_times import require

from . import url_woo
from .native_display import desktop
from .woo import runtime

PATH = runtime.ROOT / "results/pin-live.json"
SITE = "https://offerwatch.invalid"
ROOT = "/wp-json/"
CATALOG = ROOT + "wc/store/v1/products"
LINKS = ROOT + "wp/v2/product"


def now():
    return time.time_ns() // 1000000


@contextmanager
def shop():
    original = runtime.HERE
    source = (original / "bootstrap.php").read_text()
    role = (
        "if ($role==='pin') {require __DIR__.'/../pin_live.php';exit(1);}\n"
        "if ($role==='url_woo') {require __DIR__.'/../url_woo.php';ow_reply(uw_run($input));}\n"
    )
    for marker, body in [
        ("if ($role==='store_return')", role),
        ("$_SERVER['REMOTE_ADDR']='127.0.0.1';", url_woo.ENTRY),
    ]:
        require(source.count(marker) == 1)
        source = source.replace(marker, body + marker)
    source = source.replace("__DIR__", "'" + str(original).replace("'", "\\'") + "'")
    with (
        tempfile.TemporaryDirectory(dir="/tmp") as tmp,
        patch.object(runtime, "HERE", Path(tmp)),
    ):
        (Path(tmp) / "bootstrap.php").write_text(source)
        with runtime.store(zone="Asia/Seoul", bytecode=True) as ask:
            samples = url_woo.seeds(98)
            seeds = {
                key: v
                for key, v in samples.items()
                if key in ("ascii", "mixed") or key.startswith("bulk")
            }
            ids = ask("url_woo", op="seed", seeds=seeds)
            ask("url_woo", op="style", style="normal")
            index = ask("url_woo", op="index", ids=ids)
            yield ask, index


def tls(folder):
    key, cert = folder / "key.pem", folder / "cert.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:P-256",
            "-subj",
            "/CN=offerwatch.invalid",
            "-addext",
            "subjectAltName=DNS:offerwatch.invalid",
            "-nodes",
            "-keyout",
            key,
            "-out",
            cert,
            "-days",
            "1",
        ],
        check=True,
        stderr=subprocess.DEVNULL,
        timeout=10,
    )
    keydata = subprocess.check_output(
        ["openssl", "pkey", "-in", key, "-pubout", "-outform", "DER"]
    )
    spki = base64.b64encode(hashlib.sha256(keydata).digest()).decode()
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    return ctx, spki


def query(ask, path):
    answer = ask("url_woo", op="rest", uri=path)
    require(answer["status"] == 200)
    # The PHP fixture is HTTP-only. Terminate TLS locally and project just its scheme.
    body = json.dumps(answer["rows"], ensure_ascii=False, separators=(",", ":"))
    raw = body.replace(url_woo.HOST + "/", SITE + "/").encode()
    return raw


@contextmanager
def relay(ask, ids, folder, *, delivery=False, board=None, pulse=None):
    traffic = []
    changes = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            require(self.headers["Host"] == "offerwatch.invalid")
            url = urlsplit(self.path)
            static = {
                "/offerwatch-board.json": board,
                "/offerwatch-pulse.json": pulse,
            }.get(self.path)
            if static is not None:
                require(
                    not any(
                        self.headers.get(k)
                        for k in ("Cookie", "Authorization", "Referer")
                    )
                )
                raw = static()
                traffic.append(
                    {
                        "at": now(),
                        "path": self.path,
                        "rows": json.loads(raw),
                        "bytes": len(raw),
                    }
                )
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(raw)
                return
            require(url.path in (CATALOG, LINKS))
            args = parse_qs(url.query)
            require(
                (delivery or "95017" not in self.path)
                and not any(
                    self.headers.get(k) for k in ("Cookie", "Authorization", "Referer")
                )
            )
            allowed = {"slug", "include", "per_page", "_fields", "orderby"}
            if delivery and url.path == CATALOG:
                allowed.add("offerwatch_check")
                require(
                    len(args["offerwatch_check"]) == 1
                    and len(args["offerwatch_check"][0]) == 32
                )
            require(set(args) <= allowed)
            require(len(self.path) <= 1800)
            begin = now()
            if "orderby" in args and not changes and pulse is None:
                reply = (
                    ask("parcel_live", op="revise")
                    if delivery
                    else ask("pin", op="withdraw", ids=ids)
                )
                changes.extend(reply["changed"])
            raw = query(ask, self.path)
            traffic.append(
                {
                    "at": begin,
                    "prepared": now(),
                    "path": self.path,
                    "bytes": len(raw),
                    "cookie": False,
                    "authorization": False,
                    "referrer": False,
                    "rows": json.loads(raw),
                }
            )
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=UTF-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

    ctx, spki = tls(folder)
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port, spki, traffic, changes
        finally:
            server.shutdown()
            thread.join()


@contextmanager
def browser():
    with subprocess.Popen(
        ["node", runtime.ROOT / "optional/pin_browser.cjs"],
        env={k: os.environ[k] for k in ("HOME", "PATH", "NODE_PATH")},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as proc:

        def command(op, **kwargs):
            proc.stdin.write(json.dumps({"op": op, **kwargs}) + "\n")
            proc.stdin.flush()
            require(select.select([proc.stdout], [], [], 35)[0], "No browser reply")
            line = proc.stdout.readline()
            require(line, "Browser stopped")
            return json.loads(line)

        try:
            yield command
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.terminate()


def measure(delay):
    with shop() as (ask, idx), desktop() as screen, browser() as cmd:
        folder = Path(screen.env["HOME"])
        rows = list(idx["rows"].values())
        require(len(rows) == 100)
        ids = [r["id"] for r in rows]
        paths = [unquote(r["url"].replace(url_woo.HOST, SITE)) for r in rows]
        with relay(ask, ids, folder) as (port, spki, traffic, changes):
            version = cmd(
                "init", env=screen.env, port=port, certificate=spki, paths=paths
            )
            print("chromium", version, flush=True)
            time.sleep(0.5)
            blank = screen.stable()
            cmd("calibrate")
            target = screen.stable(blank)
            cmd("hide")
            require(screen.stable(target) == blank)
            require(not traffic)
            cmd("single")
            single = screen.stable(blank)
            cmd("hide")
            require(screen.stable(single) == blank and single != target)
            state = cmd("arm", delay=delay, fast=delay is None)
            print("armed", len(traffic), state["text"], flush=True)
            require(len(traffic) == 2 and state["plan"]["runs"] == 0)
            require(all(cmd("empty")))
            cmd("close")
            cmd("open")
            require(all(cmd("empty")))
            dropped = ask("pin", op="drop", ids=ids)["changed"]
            changed = now()
            due = state["plan"]["next"]
            print("changed", len(dropped), "due in ms", due - changed, flush=True)
            require(len(dropped) == 100 and changed < due)
            time.sleep(max(0, (due - now() - 500) / 1000))
            frames = []
            while now() < due + 12000:
                snap = screen.snapshot()
                frames.append(
                    [
                        now() - due,
                        "shown"
                        if snap == target
                        else "blank"
                        if snap == blank
                        else "other",
                    ]
                )
                if len(frames) > 15 and all(x[1] == "shown" for x in frames[-15:]):
                    break
                time.sleep(0.015)
            shown = cmd("inspect")
            print("display", frames[-1], len(traffic), shown["text"], flush=True)
            require(
                len(traffic) == 4
                and shown["plan"]["events"]
                and frames[-1][1] == "shown"
            )
            extra = []
            if delay is None:
                cmd("dismiss")
                require(screen.stable(target) == blank)
                # One unchanged tick, then observe a high price, then the same low price again.
                for op in ("same", "high", "return"):
                    due += 60000
                    if op != "same":
                        require(ask("pin", op=op, ids=ids)["changed"] == [ids[50]])
                    at = now()
                    require(at < due and all(cmd("empty")))
                    time.sleep(max(0, (due - now() - 500) / 1000))
                    seen = []
                    while now() < due + 8000:
                        snap = screen.snapshot()
                        seen.append(
                            [
                                now() - due,
                                "blank"
                                if snap == blank
                                else "one"
                                if snap == single
                                else "other",
                            ]
                        )
                        if (
                            op == "return"
                            and len(seen) > 15
                            and all(x[1] == "one" for x in seen[-15:])
                        ):
                            break
                        time.sleep(0.02)
                    paid = cmd("inspect")
                    print(
                        op,
                        len(traffic),
                        paid["text"],
                        len(paid["plan"]["events"]),
                        seen[-1],
                        flush=True,
                    )
                    extra.append(
                        {"op": op, "due": due, "at": at, "frames": seen, "state": paid}
                    )
            stop = cmd("stop")
            require(screen.stable(single if extra else target) == blank)
            cmd("quit")
            return {
                "wp": idx["wp"],
                "woo": idx["woo"],
                "chromium": version,
                "timing_override_ms": delay,
                "rows": rows,
                "paths": paths,
                "dropped": dropped,
                "drop_at": changed,
                "withdrawn": changes,
                "armed": state,
                "received": shown,
                "stopped": stop,
                "blank": blank,
                "expected": target,
                "one": single,
                "extra": extra,
                "frames": frames,
                "traffic": traffic,
                "orders": ask("orders")["count"],
            }


def summary(data):
    rows = data["rows"]
    ids = [r["id"] for r in rows]
    require(len(rows) == 100 and len(set(ids)) == 100 and data["orders"] == 0)
    start = data["armed"]["plan"]
    receipt = data["received"]["plan"]
    stop = data["stopped"]
    require(start["limit"] == 95017 and start["runs"] == 0 and start["count"] == 3)
    require(
        [r["id"] for r in start["rows"]] == ids
        and all(r["price"] == 97000 and r["left"] == 3 for r in start["rows"])
    )
    require(data["dropped"] == ids and data["withdrawn"] == ids[:3])
    require(
        len(data["traffic"]) == (8 if data.get("extra") else 4)
        and start["start"] < data["drop_at"] < start["next"]
    )
    calls = data["traffic"]
    require(
        all(
            not (r["cookie"] or r["referrer"] or r["authorization"])
            and "95017" not in r["path"]
            and len(r["path"]) <= 1800
            for r in calls
        )
    )
    require([len(r["rows"]) for r in calls[:4]] == [100, 100, 100, 80])
    require({r["id"] for r in calls[3]["rows"]} == set(ids[:80]))
    require(
        receipt["runs"] == 1 and len(receipt["events"]) == 1 and not receipt["failed"]
    )
    event = receipt["events"][0]
    require(event["receipt"] == "accepted" and len(event["hits"]) == 77)
    require({r["id"] for r in event["hits"] if r["price"] == 94000} == set(ids[3:80]))
    require(receipt["unknown"] == 13 and data["blank"] != data["expected"])
    require(
        not stop.get("plan")
        and not any(stop[k] for k in ("alarms", "session", "stored", "notes"))
    )
    stamps = [t for t, s in data["frames"] if s == "shown"]
    require(len(stamps) >= 15 and 0 < min(stamps) < max(stamps))
    if data.get("extra"):
        require(
            start["interval"] == 60000
            and start["end"] - start["start"] == 3600000
            and data["timing_override_ms"] is None
        )
        require([r["op"] for r in data["extra"]] == ["same", "high", "return"])
        for i, extra in enumerate(data["extra"], 2):
            require(extra["at"] < extra["due"] == start["start"] + i * 60000)
            require(extra["state"]["plan"]["runs"] == i)
            events = extra["state"]["plan"]["events"]
            if i < 4:
                require(
                    events == receipt["events"]
                    and {s for _, s in extra["frames"]} == {"blank"}
                )
            else:
                require(
                    len(events) == 2
                    and events[0]["hits"] == [{"id": ids[50], "price": 94000}]
                )
                require(
                    events[0]["receipt"] == "accepted"
                    and extra["frames"][-1][1] == "one"
                )
    return {
        "discovery_requests": 2,
        "first_check": 1,
        "confirmation": 1,
        "response_bytes": [r["bytes"] for r in calls],
        "eligible": 77,
        "first_frame_ms_after_due": min(stamps),
        "screens": 1,
        "orders": 0,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    cli.add_argument("--full", action="store_true")
    args = cli.parse_args()
    target = PATH.with_name("pin-full.json") if args.full else PATH
    data = (
        measure(None if args.full else 40000)
        if args.measure
        else json.loads(target.read_bytes())
    )
    print(summary(data))
    if args.measure:
        target.write_text(
            json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
        )
