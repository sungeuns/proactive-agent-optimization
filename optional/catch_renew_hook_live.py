"""Two disposable local stores. Invoked only by catch_renew_hook_run.sh."""

import base64
import hmac
import json
import re
import secrets
import shutil
import socket
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from .woo import runtime

HERE = Path(__file__).resolve().parent
ARMS = ("native", "proof")


def need(ok):
    if not ok:
        raise ValueError("Invalid isolated webhook observation")


def now():
    return time.time_ns() // 1000000


def utc(value):
    if value is None:
        return 0
    return (
        int(datetime.fromisoformat(value).replace(tzinfo=timezone.utc).timestamp())
        * 1000
    )


class Receiver(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        try:
            self.observe()
            self.send_response_only(204)
        except Exception:  # noqa: BLE001 - keep HTTP details out of error logs.
            self.server.failed = True
            self.send_response_only(400)
        self.end_headers()

    def observe(self):
        length = int(self.headers["Content-Length"])
        need(0 < length < 100000)
        arm = self.path.removeprefix("/")
        need(arm in ARMS)
        raw = self.rfile.read(length)
        ms = now()
        if re.fullmatch(b"webhook_id=[1-9][0-9]*", raw):
            self.server.pings.append(arm)
            return
        need(self.headers["X-WC-Webhook-Topic"] == "product.updated")
        need(self.headers["Content-Type"] == "application/json")
        signed = hmac.digest(self.server.keys[arm].encode(), raw, "sha256")
        need(
            hmac.compare_digest(
                self.headers["X-WC-Webhook-Signature"],
                base64.b64encode(signed).decode(),
            )
        )
        b = json.loads(raw)
        sku = b["sku"]
        need(re.fullmatch("WX-10[1-8]", sku))
        need(
            b["status"] == "publish"
            and b["type"] == "simple"
            and b["stock_status"] == "instock"
        )
        need(("ow_regular" in b) == (arm == "proof"))
        proof = b.pop("ow_regular", None)
        need(
            proof is None
            or (
                isinstance(proof, list)
                and len(proof) == 2
                and all(type(v) is int for v in proof)
            )
        )
        need(type(b["on_sale"]) is bool)
        hidden = b"_ow_test_last_regular" in raw
        self.server.pairs.setdefault(sku, {}).setdefault(arm, []).append(b)
        self.server.packets.append(
            [
                arm,
                ms,
                len(raw),
                hidden,
                sku,
                int(b["price"]),
                int(b["regular_price"]),
                int(b["sale_price"] or 0),
                b["on_sale"],
                utc(b["date_on_sale_from_gmt"]),
                utc(b["date_on_sale_to_gmt"]),
                utc(b["date_modified_gmt"]),
                proof,
            ]
        )


def bootstrap(dest):
    for name in ("patch.php", "hooks.php"):
        shutil.copyfile(runtime.HERE / name, dest / name)
    # The original helper's limit (20) would truncate two sets of 13 jobs.
    queue = (runtime.HERE / "nativequeue.php").read_text()
    (dest / "nativequeue.php").write_text(
        queue.replace("'per_page'=>20", "'per_page'=>64")
    )
    for name in ("saves", "hook"):
        shutil.copyfile(HERE / f"catch_renew_{name}.php", dest / f"{name}.php")
    code = (runtime.HERE / "bootstrap.php").read_text()
    marker = "if ($role==='discovery') {"
    need(code.count(marker) == 1)
    (dest / "bootstrap.php").write_text(
        code.replace(
            marker, "if ($role==='hook') require __DIR__.'/hook.php';\n" + marker
        )
    )


def sample(name, server):
    server.keys = {arm: secrets.token_hex(32) for arm in ARMS}
    server.failed = False
    server.pings = []
    steps = []
    with runtime.store(bytecode=True) as ask:
        versions = ask("versions")

        def step(op, round=0, **kwargs):
            server.packets, server.pairs = [], {}
            data = ask("hook", op=op, round=round, **kwargs)
            need(not server.failed)
            data.update(
                round=round,
                packets=server.packets,
                equal=all(
                    p.get("native") == p.get("proof") for p in server.pairs.values()
                ),
            )
            steps.append(data)
            print(
                name,
                round,
                op,
                len(data["eligible"]),
                len(data["pending"]),
                len(server.packets),
                file=sys.stderr,
                flush=True,
            )
            return data

        step("seed")
        step("inspect")
        step("register", keys=server.keys)
        for i in (1, 2):
            step("normal", i)
            step("inspect", i)
            if name == "drained":
                step("run", i)
            step("again", i)
            step("inspect", i)
            step("run", i)
        need(not server.failed)
    return {"versions": versions, "pings": server.pings, "steps": steps}


def main():
    need(Path.cwd() == Path("/lab") and socket.if_nameindex() == [(1, "lo")])
    with (
        HTTPServer(("127.0.0.1", 8080), Receiver) as server,
        tempfile.TemporaryDirectory() as d,
    ):
        bootstrap(Path(d))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with patch.object(runtime, "HERE", Path(d)):
                data = {name: sample(name, server) for name in ("batched", "drained")}
        finally:
            server.shutdown()
            thread.join()
        print(json.dumps(data, separators=(",", ":")))


if __name__ == "__main__":
    main()
