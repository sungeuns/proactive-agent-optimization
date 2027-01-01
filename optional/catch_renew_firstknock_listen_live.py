"""Run the shipped client against loopback HTTP backed by a real temporary product API."""

import json
import sys
import threading
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_firstknock_listen as client

from . import catch_renew_firstknock_store as lab

need = lab.need
ROOT = lab.ROOT
EXAMPLE = ROOT / "examples/firstknock.json"
PLAN = ROOT / "research/catch-renew-firstknock-listen.ko.md"
OUT = ROOT / "results/measured/catch-renew-firstknock-listen.json"
SETUP = lab.prepare


def sources():
    files = [
        Path(__file__).resolve(),
        Path(client.__file__),
        Path(client.app.__file__),
        EXAMPLE,
        PLAN,
        Path(lab.__file__),
        lab.PLUGIN,
    ]
    return {str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in files}


def prepare(folder):
    SETUP(folder)
    p = folder / "manual.php"
    code = p.read_text()
    mark = "$api=['description'"
    need(code.count(mark) == 1)
    p.write_text(
        code.replace(mark, "if (!empty($input['full'])) ow_reply($doc);\n" + mark)
    )


def test(shop):
    events = []
    config = json.loads(EXAMPLE.read_bytes())
    need(config["id"] == shop.seed["id"])
    need(shop.call("auto", "activate")["active"])
    for other in (False, True):
        need(shop.call("auto", "edit", state="enable", other=other)["saved"])

    def price(n, other=False):
        r = shop.call("knock", "move", price=n, other=other)
        need(r == {"price": n, "error": False})

    price(118000)
    old = json.dumps(shop.call("read", full=True)).encode()
    urls = {client.SIGNAL: "marker", client.product(config["id"]): "product"}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            kind = urls.get(self.path)
            need(
                kind
                and not self.headers.get("Cookie")
                and not self.headers.get("Authorization")
            )
            need(
                self.headers.get("Cache-Control") == "no-store"
                and not self.headers.get("If-None-Match")
            )
            status = 200
            if kind == "marker":
                raw = shop.stamp().encode()
                if scenario == "missing":
                    status = 404
                    raw = b""
            elif scenario == "stale":
                raw = old
            elif scenario == "broken":
                status = 503
                raw = b""
            else:
                raw = json.dumps(shop.call("read", full=True)).encode()
            requests.append([kind, status, len(raw)])
            self.send_response(status)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            agent = client.Listener(config, client.local(server.server_port))
            for scenario in (
                "start",
                "same",
                "elsewhere",
                "follow",
                "missing",
                "again",
                "broken",
                "recover",
                "stale",
                "retry",
                "end",
            ):
                if scenario == "elsewhere":
                    price(89000, True)
                if scenario == "broken":
                    price(117000)
                if scenario == "stale":
                    old = json.dumps(shop.call("read", full=True)).encode()
                    price(105000)
                requests = []
                decision = agent.step()
                events.append(
                    {"scenario": scenario, "requests": requests, "decision": decision}
                )
                print(scenario, decision, requests, file=sys.stderr, flush=True)
        finally:
            server.shutdown()
            worker.join(timeout=4)
    return {"versions": shop.versions, "events": events}


if __name__ == "__main__":
    lab.isolated()
    results = []
    with patch.object(lab, "prepare", prepare):
        for zone in ("Asia/Seoul", "UTC"):
            with lab.shop(zone) as s:
                results.append(test(s))
    print(json.dumps({"sources": sources(), "shops": results}, indent=2))
