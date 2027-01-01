"""Loopback signal experiment. Device-only subscriptions, admission and checkout."""

import http.client
import queue
import re
import socket
import ssl
import threading
import time
from contextlib import contextmanager
from unittest.mock import patch

from tools import offerwatch_catch_source_cart as cart
from tools import offerwatch_catch_sync as wire
from tools import offerwatch_catch_sync_client as sync

wake, need = wire.wake, wire.need
SERIES, SKU = "Coast", "SKU0000"
ARMS = ("cold", "poll", "event", "echo")
STREAMS = ("event", "echo")
now = wake.millis
LOCAL = threading.local()
FAIL = sync.FAIL


def until(ms):
    left = ms - now()
    if left > 0:
        time.sleep(left / 1000)


def count(data):
    need(re.fullmatch(rb"[1-9][0-9]{0,2}\n", data))
    value = int(data)
    wake.positive(value, 168)
    return value


def frame(response):
    token = response.readline(16)
    need(token.startswith(b"id: "))
    number = count(token[4:])
    need(
        response.readline(16) == b"data: " + token[4:] and response.readline(2) == b"\n"
    )
    return number


class Link:
    """One connection, never shared between devices or origins."""

    def __init__(self, home):
        self.home = home
        self.scope, series, self.host, self.port, self.ca = sync.settings(home, True)
        need(series == SERIES and self.host == "127.0.0.1")
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.ctx.hostname_checks_common_name = False
        self.ctx.load_verify_locations(cadata=self.ca.decode("ascii"))
        self.conn = None

    def open(self, timeout=3):
        if self.conn is None:
            self.conn = http.client.HTTPSConnection(
                self.host, self.port, context=self.ctx, timeout=timeout
            )
        return self.conn

    def close(self):
        if self.conn:
            self.conn.close()
            self.conn = None

    def fetch(self, path, mime, bound, body=None):
        need(path in ("/check", "/revision", wire.ROUTE))
        headers = {"Cache-Control": "no-store"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        try:
            conn = self.open()
            conn.request(
                "GET" if body is None else "POST", path, body=body, headers=headers
            )
            with conn.getresponse() as response:
                hdr = response.headers
                need(hdr.get_all("Cache-Control") == ["no-store"])
                need("Transfer-Encoding" not in hdr and "Content-Encoding" not in hdr)
                fields = hdr.get_all("Content-Length", [])
                need(len(fields) == 1 and re.fullmatch(r"0|[1-9][0-9]{0,7}", fields[0]))
                size = int(fields[0])
                need(size <= bound and response.length == size)
                raw = response.read(size)
                need(
                    response.status == 200
                    and len(raw) == size
                    and hdr.get_all("Content-Type") == [mime]
                )
                return raw
        except FAIL:
            self.close()
            raise

    def exchange(self, host, port, ca, message, start):
        need((host, port, ca) == (self.host, self.port, self.ca))
        sync.remaining(start)
        packet = self.fetch(wire.ROUTE, "application/octet-stream", wire.BOUND, message)
        sync.remaining(start)
        return packet

    def check(self, obj):
        result = wake.decode(
            self.fetch("/check", "application/json", 4096, wake.encode(obj))
        )
        need(type(result) is dict)
        return result


@contextmanager
def transports():
    """Select transport only inside the experiment, leaving Sync's validation intact."""
    cold = sync.exchange

    def dispatch(*args):
        link = getattr(LOCAL, "warm", None)
        return (link.exchange if link else cold)(*args)

    with patch.object(sync, "exchange", dispatch):
        yield


class Listener:
    def __init__(self, home):
        self.link = Link(home)
        self.queue = queue.Queue(maxsize=64)
        self.done = threading.Event()
        self.trace = []
        self.socket = None
        self.cpu = 0
        self.thread = threading.Thread(target=self.run, daemon=True)

    def run(self):
        cpu = time.thread_time_ns()
        while not self.done.is_set():
            try:
                conn = self.link.open(12)
                conn.request("GET", "/events", headers={"Cache-Control": "no-store"})
                self.socket = conn.sock
                with conn.getresponse() as response:
                    need(response.status == 200)
                    need(
                        response.headers.get_all("Content-Type")
                        == ["text/event-stream"]
                    )
                    need(response.headers.get_all("Cache-Control") == ["no-store"])
                    need(
                        "Transfer-Encoding" not in response.headers
                        and "Content-Encoding" not in response.headers
                    )
                    initial = True
                    while not self.done.is_set():
                        number = frame(response)
                        item = [now(), number, int(initial)]
                        self.trace.append(item)
                        self.queue.put_nowait(item)
                        initial = False
            except (*FAIL, queue.Full):
                if not self.done.is_set():
                    self.trace.append([now(), 0, 0])
            finally:
                self.socket = None
                self.link.close()
            self.done.wait(0.3)
        self.cpu = (time.thread_time_ns() - cpu) // 1000

    def stop(self):
        self.done.set()
        sock = self.socket
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self.thread.join(14)
        need(not self.thread.is_alive())


def checkout(link, db, path, view, label, step, consent=True):
    step["evidence_at"] = now()
    info = link.check({"op": "latest"})
    step["evidence"] = info
    info = info | {"consent": consent}
    reply = cart.handle("confirm", db, SERIES, path, info)
    step["confirm"] = {k: v for k, v in reply.items() if k != "request"}
    if reply["status"] != "checkout":
        return
    step["ask"] = now()
    basket = link.check({"op": "cart", "sku": SKU})
    step["basket"] = basket
    request = info | {"request": reply["request"], "cart": basket}
    card = cart.handle("quote", db, SERIES, path, request)
    step["quote"] = card
    if card["status"] == "local_card":
        step["id"] = view.send(label, card)
    step["repeat"] = cart.handle("quote", db, SERIES, path, request)["status"]


class Device:
    def __init__(self, root, service, arm, label, index, view):
        self.root = root / label
        self.root.mkdir(mode=0o700)
        self.home = self.root / "store"
        self.copy = self.home / sync.COPY
        service.trust(self.home)
        self.channel = Link(self.home)
        self.cart = Link(self.home)
        self.stream = Listener(self.home) if arm in STREAMS else None
        self.arm, self.label, self.slot, self.view = arm, label, index, view
        self.rev = 0
        self.retry = 0
        self.streak = 0
        self.rounds = []

    def enroll(self, epoch, stop):
        self.db = self.root / f"watch-{epoch}.db"
        watch = {"series": SERIES, "sku": SKU, "cap": 100000, "stop": stop // 1000}
        t = now()
        event = ["arm", t]
        if self.rev:
            raw = wake.source.load(self.copy)
            meta = wake.source.metadata(raw, SERIES)
            need(meta["lines"] == self.rev)
            event = ["register", t, meta["end"], raw.decode("ascii")]
        reply = wake.device.handle(self.db, event, watch)
        self.row = {
            "enroll": [t, self.rev, reply["status"], now()],
            "changes": [],
            "reads": [],
            "ticks": [],
            "skip": 0,
        }
        self.rounds.append(self.row)

    def changed(self, receipt):
        record = {
            "rev": self.rev,
            "received": now(),
            "digest": receipt["sha256"],
            "end": receipt["end"],
        }
        self.row["changes"].append(record)
        raw = wake.source.load(self.copy)
        need(wire.seller.stamp(raw) == receipt["sha256"])
        reply = wake.consume(self.db, wake.Snapshot(SERIES, receipt["end"], raw))
        record["watch"] = reply
        if reply["status"] == "fetch":
            try:
                checkout(self.cart, self.db, self.copy, self.view, self.label, record)
            except FAIL as exc:
                record["hold"] = type(exc).__name__
            finally:
                self.cart.close()
        record["done"] = now()

    def read(self, why):
        t = now()
        try:
            result = sync.sync(self.home, lab=True)
        except FAIL:
            self.row["reads"].append([t, why, 0, now()])
            if self.arm != "cold":
                self.streak += 1
                self.retry = (
                    now()
                    + min(300, 35 * (2 ** min(3, self.streak - 1)))
                    + self.slot * 7
                )
            return
        number = result["lines"]
        self.row["reads"].append([t, why, number, now()])
        need(self.rev <= number)
        self.retry = self.streak = 0
        if number > self.rev:
            self.rev = number
            self.changed(result)

    def scheduled(self, start, stop, wave):
        point = start + wave * 25
        while point < stop and not self.abort.is_set():
            step = min(point, self.retry or point)
            if step >= stop:
                break
            until(step)
            t = now()
            if t >= stop:
                break
            if point > t:
                self.read("retry")
                continue
            if self.arm == "cold":
                self.read("timer")
            else:
                try:
                    remote = count(self.channel.fetch("/revision", "text/plain", 4))
                except FAIL:
                    remote = 0
                self.row["ticks"].append([t, remote, now()])
                if remote > self.rev or (self.retry and t >= self.retry):
                    self.read("change" if remote > self.rev else "retry")
            point += 300
            missed = max(0, (now() - point + 299) // 300)
            self.row["skip"] += missed
            point += 300 * missed

    def subscription(self, start, stop):
        repair = start + 30000
        while now() < stop and not self.abort.is_set():
            t = now()
            if t >= repair:
                self.read("repair")
                repair += 60000
                continue
            if self.retry and t >= self.retry:
                self.read("retry")
                continue
            wait = min(stop, repair, self.retry or stop)
            try:
                _, number, reconnect = self.stream.queue.get(
                    timeout=min(1, max(0, wait - t) / 1000)
                )
            except queue.Empty:
                continue
            if reconnect or number > self.rev:
                self.read("open" if reconnect else "change")

    def run(self, start, period, waves, abort):
        self.abort = abort
        cpu = time.thread_time_ns()
        LOCAL.warm = self.channel if self.arm in ("poll", "echo") else None
        try:
            if self.stream:
                until(start)
                self.stream.thread.start()
            for wave in range(waves):
                if self.abort.is_set():
                    break
                base = start + wave * period
                until(base)
                self.enroll(wave, base + period)
                if self.stream:
                    self.subscription(base, base + period)
                else:
                    self.scheduled(base, base + period, wave)
            self.abort.wait(max(0, start + waves * period - now()) / 1000)
        finally:
            LOCAL.warm = None
            self.channel.close()
            self.cart.close()
            if self.stream:
                self.stream.stop()
        return {
            "rounds": self.rounds,
            "cpu_us": (time.thread_time_ns() - cpu) // 1000,
            "stream_cpu_us": self.stream.cpu if self.stream else 0,
            "hints": self.stream.trace if self.stream else [],
            "last": self.rev,
        }
