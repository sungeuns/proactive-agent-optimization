"""Four concurrent loopback readers of a single two-SKU WooCommerce publication."""

import gzip
import re
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Barrier, Lock, Thread

from tools import lantern_latch_pulse as p
from tools import lantern_latch_pulse_hybrid as h

from . import lantern_latch_pulse_http as lab

ARMS = ("current_html", "current_json", "history_html", "hybrid")
SKUS = {"SKU0000", "SKU0001"}
DELAY_MS = 20
HOST = "127.0.0.1"
need, now = p.need, p.f.now


def make(shop_db, after):
    """Read all representations under one publisher lock, without any device data."""
    with p.locked(shop_db, "publisher") as shop:
        catalog = p.public(shop, 0)
        seq = catalog["head"][0]
        prices = catalog["prices"]
        need(type(after) is int and 0 <= after < seq and set(prices) == SKUS)
        history = p.public(shop, after)
        return {
            "current_html": prices.copy(),
            "current_json": prices.copy(),
            "history_html": history,
            "hybrid": p.wire.pack(history, prices)
            if after and seq - after > 1
            else prices.copy(),
        }


def encode(arm, doc):
    need(arm in ARMS and type(doc) is dict)
    if "series" in doc:
        need(arm in ("history_html", "hybrid"))
        p.series_id(doc["series"])
        if "head" in doc:
            need(arm == "history_html")
            p.validate(doc, doc["series"], "head prices")
            need(set(doc["prices"]) == SKUS)
            p.totals(doc["prices"])
        else:
            versions = (1,) if arm == "history_html" else (1, 2)
            p.validate(doc, doc["series"], "base steps", versions)
    else:
        need(arm != "history_html" and set(doc) == SKUS)
        p.totals(doc)
    return lab.render(doc, "pulse_html" if arm == "history_html" else arm)


def decode(arm, raw):
    """The HTML reader is specific to the matched Korean table template."""
    need(arm in ARMS and type(raw) is bytes and 0 < len(raw) <= p.LIMIT)
    try:
        if arm == "history_html":
            # The earlier template reader accepts only word characters in the series.
            match = re.search(rb"<h1>([A-Za-z][A-Za-z0-9_.-]{0,47}) ", raw)
            need(match is not None)
            label = match[1]
            template = raw[: match.start(1)] + b"Lab" + raw[match.end(1) :]
            result = lab.decode(template, "pulse_html")
            result["series"] = label.decode("ascii")
        else:
            result = lab.decode(raw, arm)
        need(encode(arm, result) == raw)
        return result
    except (AttributeError, TypeError, KeyError, IndexError) as exc:
        raise ValueError("Unexpected publication format") from exc


def snapshot(device, series, prices, seq, at, after):
    """Only an observed crossing can start work here. Never fabricate hidden prices."""
    p.totals(prices)
    head = p.checkpoint(series, seq, at, prices)
    with p.locked(device, "agent") as state:
        if state.get("closed"):
            return p.reply(state, "withdrawn")
        need(state["series"] == series and state["prices"].keys() == prices.keys())
        if head == state["head"]:
            return p.reply(state, "duplicate")
        need(state["head"][0] == after < seq and state["head"][1] < at)
        pending = state["pending"]
        for sku, cap in state["caps"].items():
            if prices[sku] > cap:
                pending.pop(sku, None)
            elif state["prices"][sku] > cap:
                pending[sku] = {"origin": seq}
            if sku in pending:
                pending[sku].update(through=seq, total=prices[sku])
        state.update(head=head, prices=prices)
        return p.reply(state, "updated")


def apply(arm, device, doc, series, caps, seq, at, after):
    p.series_id(series)
    p.f.positive(seq)
    need(arm in ARMS and type(at) is int and type(after) is int and 0 <= after < seq)
    if not after:
        if arm == "history_html":
            need(doc["head"][1] == at)
            return p.enroll(device, series, caps, doc, seq)
        return h.read(device, series, caps, seq, at, doc)
    if arm.startswith("current"):
        return snapshot(device, series, doc, seq, at, after)
    if arm == "history_html" or seq - after > 1:
        need(doc["series"] == series and doc["base"][0] == after)
        need(len(doc["steps"]) == seq - after and doc["steps"][-1][1] == at)
    if arm == "history_html":
        return p.sync(device, doc, seq)
    return h.advance(device, series, seq, at, doc)


def mime(arm):
    return "text/html; charset=utf-8" if arm.endswith("html") else "application/json"


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        response = self.server.replies.get(self.path)
        if response is None or self.headers.get("Accept-Encoding") != "gzip":
            self.send_error(404)
            return
        arm, seq, at, body = response
        time.sleep(DELAY_MS / 1000)
        self.send_response(200)
        self.send_header("Content-Type", mime(arm))
        self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Revision", str(seq))
        self.send_header("X-Observed-At", str(at))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


@contextmanager
def relay():
    """Serve in-memory fixtures only for the duration of a matched round."""
    with ThreadingHTTPServer((HOST, 0), _Handler) as server:
        server.replies = {}
        server.round_lock = Lock()
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.04})
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


def receive(server, docs, devices, series, caps, seq, at, after):
    """Each reader gets a separate connection, the same delay and its own device."""
    need(server.server_address[0] == HOST)
    need(
        set(devices) == set(docs) == set(ARMS)
        and len(set(devices.values())) == len(ARMS)
    )
    p.f.positive(seq)
    need(type(at) is int and type(after) is int and 0 <= after < seq)
    raws = {arm: encode(arm, docs[arm]) for arm in ARMS}
    replies = {
        "/" + arm: (arm, seq, at, gzip.compress(raw, compresslevel=6, mtime=0))
        for arm, raw in raws.items()
    }
    gate = Barrier(len(ARMS), timeout=4)

    def fetch(arm):
        connection = HTTPConnection(HOST, server.server_port, timeout=5)
        try:
            gate.wait()
            start = now()
            connection.request("GET", "/" + arm, headers={"Accept-Encoding": "gzip"})
            res = connection.getresponse()
            need(res.status == 200 and res.getheader("Content-Type") == mime(arm))
            need(
                res.getheader("X-Revision") == str(seq)
                and res.getheader("X-Observed-At") == str(at)
            )
            need(res.getheader("Content-Encoding") == "gzip")
            data = res.read(p.LIMIT + 1)
            fetched = now()
            need(data == replies["/" + arm][3])
        finally:
            connection.close()
        raw = gzip.decompress(data)
        need(raw == raws[arm])
        doc = decode(arm, raw)
        answer = apply(arm, devices[arm], doc, series, caps, seq, at, after)
        return {
            "start": start,
            "fetched": fetched,
            "end": now(),
            "raw": len(raw),
            "gzip": len(data),
            "sha256": lab.digest(raw),
            "answer": answer,
        }

    with server.round_lock:
        server.replies = replies
        try:
            with ThreadPoolExecutor(len(ARMS)) as pool:
                return dict(zip(ARMS, pool.map(fetch, ARMS), strict=True))
        finally:
            server.replies = {}
