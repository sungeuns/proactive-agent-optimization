"""Six independent local HTTP reads, then guest quote checks against one live shop."""

import http.client
import json
import socket
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstgrid_arms as arms
from .woo import runtime

HERE = Path(__file__).resolve().parent
PHP = HERE / "catch_renew_firstgrid.php"
RUNNER = HERE / "catch_renew_firstgrid_run.sh"
need = arms.need


def now():
    return time.time_ns() // 1000000


def wait(t):
    time.sleep(max(0, t - now()) / 1000)


def emit(value):
    print(json.dumps(value, ensure_ascii=False), flush=True)


def read(port, mode):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
    try:
        c.request(
            "GET",
            "/" + mode,
            headers={"Accept-Encoding": "identity", "Cache-Control": "no-store"},
        )
        r = c.getresponse()
        need(r.status == 200)
        data = r.read(1_000_001)
        need(len(data) <= 1_000_000 and len(data) == int(r.getheader("Content-Length")))
        return data.decode()
    finally:
        c.close()


def trial(call, ids, kind, slot, server, pool):
    stop = now() // 1000 + 7
    base = call("base", start=stop - 30, stop=stop)
    need(len(base) == 24 and all(r["price"] == 118000 for r in base))
    pid = ids[slot]
    watch = arms.watches(base, kind)
    emit({"start": kind})
    need(sys.stdin.readline() == "ok\n")
    before = now()
    sale = call("save", id=pid, available=kind != "stock", lower=kind != "unchanged")
    api = call("api", id=pid)["body"]
    need(arms.native(api, base) == sale["rows"])
    restore = None
    if kind == "stale":
        restore = call("save", id=pid, available=True, lower=True, restore=True)
    documents = arms.snapshot(sale["rows"], api)
    server.documents = documents
    server.hits = []
    start = now()

    def work(mode):
        if not any(w["enabled"] for w in watch):
            return {"candidates": []}
        begin = now()
        raw = read(server.server_port, mode)
        arrived = now()
        chosen = arms.select(mode, raw, base, watch, arrived)
        record = {
            "begin": begin,
            "received": arrived,
            "body": arms.metadata(raw),
            "candidates": chosen,
            "parsed": now(),
        }
        if chosen:
            (item,) = [p for p in sale["rows"] if p["id"] in chosen]
            cart = call("quote", id=item["id"], fee=5001 if kind == "fee" else 5000)
            if kind == "late":
                wait(stop * 1000 + 80)
            tick = now()
            ok = arms.approve(item, cart, tick)
            record.update(quote=cart, at=tick, allowed=ok)
            if ok:
                emit(
                    {
                        "cards": [mode + " · " + item["sku"]],
                        "amount": cart["result"]["total"],
                        "stop": stop * 1000,
                    }
                )
        return record

    decisions = dict(zip(arms.MODES, pool.map(work, arms.MODES), strict=True))
    wait(stop * 1000 + 1050)
    closed = call("close", id=pid)
    return {
        "kind": kind,
        "slot": slot,
        "before": before,
        "base": base,
        "sale": sale,
        "api": api,
        "restore": restore,
        "start": start,
        "stop": stop * 1000,
        "hits": server.hits,
        "decisions": decisions,
        "closed": closed,
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        key = self.path[1:]
        need(
            key in arms.MODES
            and self.headers.get("Cache-Control") == "no-store"
            and not self.headers.get("Cookie")
        )
        self.server.hits.append([key, now()])
        data = self.server.documents[key].encode()
        self.send_response(200)
        self.send_header(
            "Content-Type",
            "application/json" if key == "api" else "text/html; charset=utf-8",
        )
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def run():
    need(Path.cwd() == Path("/lab") and socket.if_nameindex() == [(1, "lo")])
    src = (runtime.HERE / "bootstrap.php").read_text()
    tag = "if ($role==='discovery') {"
    need(src.count(tag) == 1)
    with (
        tempfile.TemporaryDirectory() as td,
        ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server,
        ThreadPoolExecutor(max_workers=6) as pool,
    ):
        folder = Path(td)
        (folder / "bootstrap.php").write_text(
            src.replace(tag, "if ($role==='grid') require __DIR__.'/grid.php';\n" + tag)
        )
        (folder / "grid.php").write_bytes(PHP.read_bytes())
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            for zone in arms.ZONES:
                with (
                    patch.object(runtime, "HERE", folder),
                    runtime.store(zone, bytecode=True) as ask,
                ):

                    def call(action, run=ask, **params):
                        return run("grid", action=action, **params)

                    ids = call("seed")
                    emit({"versions": ask("versions"), "ids": ids})
                    for kind, slot in arms.schedule(zone):
                        emit({"finished": trial(call, ids, kind, slot, server, pool)})
                        need(sys.stdin.readline() == "ok\n")
        finally:
            server.shutdown()
            worker.join(timeout=3)


if __name__ == "__main__":
    run()
