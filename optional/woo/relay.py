"""Local HTTP streams, synthetic consent and real disposable guest checkout quotes."""

import argparse
import queue
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from optional.native_trials import now, publish
from pao.core import Agent
from pao.demo import offer
from tools.relay_watch import MODES, Watch

from .buyer import setup
from .fresh import cart
from .prices import require
from .probe import ROOT, guest, seed
from .reader import SKU, candidate, page, price_of
from .receipt_trial import wait
from .screen import Session
from .skill_trial import compact
from .sweep_trial import clock
from .sweep_wire import tag
from .wake import set_sale

REPORT = ROOT / "results/relay-woo.json"
PROGRESS = ROOT / "artifacts/relay-progress.json"
LANES = ("html", "markup", "cart", "calendar", *MODES)
CASES = tuple(("normal", s, s) for s in (7, 1, 6, 3, 10, 9, 4, 8, 2, 5)) + (
    ("earlier", 10, 4),
    ("later", 4, 9),
    ("added", None, 5),
    ("delivery", 3, 3),
    ("delivery", 8, 8),
    ("noise", 7, 7),
    ("lost", 7, 7),
    ("lost", 3, 3),
    ("cancel", 6, None),
    ("revoke", 5, 5),
    ("paid", 9, 9),
)
EXTRA = (
    ("lost", 2, 2),
    ("lost", 5, 5),
    ("lost", 10, 10),
    ("lost", 2, 8),
    ("lost", None, 4),
    ("delivery", 6, 6),
    ("delivery", 10, 4),
    ("delivery", 3, 8),
    ("delivery", None, 6),
    ("paid", 3, 3),
    ("revoke", 5, 5),
)
EXTRA_LANES = ("html", "scheduled", "cart", "calendar", *MODES)
FOLLOW = REPORT.with_name("relay-follow.json")
PENDING = PROGRESS.with_name("relay-follow-progress.json")
STREAMS = (*MODES, "scheduled")
IDLE = ": idle\n\n"


def emit(k, step, at, old, current, changed, lost):
    if lost or old == current and (not changed or k == "item"):
        return IDLE
    row = {"at": at, "sku": SKU}
    if k in ("priced", "reserve", "scheduled"):
        row["krw"] = current
    return f"id: {step}\ndata: " + compact(row).decode() + "\n\n"


def calendar(first):
    return {2, 10, first} if first and first not in (2, 10) else {2, 6, 10}


class Handler(BaseHTTPRequestHandler):
    disable_nagle_algorithm = True

    def log_message(self, *args):
        pass

    def do_GET(self):
        lane = self.path[1:]
        if self.headers.get(
            "Host"
        ) != f"127.0.0.1:{self.server.server_port}" or lane not in (
            *STREAMS,
            "html",
            "markup",
        ):
            self.send_error(404)
            return
        if lane in STREAMS:
            q = self.server.channels[lane]
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            while (frame := q.get(timeout=20)) is not None:
                self.wfile.write(frame.encode("ascii"))
            return
        body = self.server.body[lane].encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def get(web, k):
    with closing(HTTPConnection("127.0.0.1", web.server_port, timeout=3)) as conn:
        conn.request("GET", "/" + k)
        res = conn.getresponse()
        require(res.status == 200, "Missing page")
        return res.read()


def transmit(web, sub, k, frame):
    web.channels[k].put(frame)
    wire = b""
    while True:
        line = sub.readline(513)
        require(line and len(wire) + len(line) <= 512, "Missing stream")
        wire += line
        if line == b"\n":
            break
    require(wire == frame.encode("ascii"), "Broken stream")
    return wire.decode("ascii")


def schedule(ask, epoch, offset):
    if offset is None:
        return set_sale(ask, epoch, None)
    at = epoch + offset
    ask("discovery", op="schedule", first=at, end=at + 2, price=100000)
    row = ask("discovery", op="scheduled_terms")
    require(
        row == {"sku": SKU, "price": 100000, "first": at, "end": at + 2}, "Wrong sale"
    )
    return [at, at + 2]


def trial(ask, product, web, pool, screens, home, spec, bodies, stack, follow=False):
    lanes = EXTRA_LANES if follow else LANES
    channels = STREAMS if follow else MODES
    kind, planned, actual = spec
    ask("terms", before_coupon=kind not in ("delivery", "paid"))
    initial = guest(ask, product)
    require(price_of(initial) == 140000, "Enrollment price")
    users = {}
    streams = {}
    web.channels = {}
    closed = set()

    def stop(k):
        if k in channels and k not in closed:
            web.channels[k].put(None)
        closed.add(k)

    for k in lanes:
        folder = home / k
        folder.mkdir()
        setup(folder, 140000)
        agent = Agent(folder / "watch.db", clock)
        sid = (folder / "id").read_text()
        require(agent.watch(sid)["state"] == "active", "Inactive")
        users[k] = (agent, sid)
    epoch = clock() + 2
    zero = epoch * 1000
    terms = schedule(ask, epoch, planned)
    first = terms[0] - epoch if terms else None
    watches = {
        k: Watch(
            k,
            SKU,
            epoch,
            epoch + 12,
            110000,
            epoch + ((first or 8) if k == "scheduled" else 8),
        )
        for k in channels
    }
    opening = {}
    for k in channels:
        q = queue.Queue()
        web.channels[k] = q
        conn = stack.enter_context(
            closing(HTTPConnection("127.0.0.1", web.server_port, timeout=4))
        )
        started = now()
        conn.request("GET", "/" + k)
        sub = conn.getresponse()
        stack.callback(sub.close)
        stack.callback(stop, k)
        require(
            sub.status == 200 and sub.getheader("Content-Type") == "text/event-stream",
            "Bad channel",
        )
        streams[k] = sub
        opening[k] = [started, now()]
    require(now() < zero - 340, "Late channel")
    screens.start(epoch, lanes, coverage_ms=12000)
    previous = policy = None
    rounds = []
    edit = revoked = None
    for step in range(12):
        wait(zero, step * 1000 + 12)
        start = now()
        if step == 1 and kind == "revoke":
            for k, (user, sid) in users.items():
                user.revoke(sid)
                stop(k)
            revoked = now()
        if step == 1 and planned != actual:
            edit = [schedule(ask, epoch, actual), now()]
        if kind == "delivery" and step == actual + 1:
            ask("terms", before_coupon=True)
        if kind == "noise" and step in (1, 3):
            ask("terms", before_coupon=True, cost=15000 + step * 1000)
        settings = pool.submit(ask, "terms_signal")
        doc = ask("discovery", op="snapshot")
        rules = settings.result()
        stamp = now()
        require(start // 1000 == stamp // 1000 == epoch + step, "Missed observation")
        web.body = doc
        price = page(doc["html"], False)
        require(price == page(doc["markup"], True), "Source mismatch")
        ids = {}
        for k in ("html", "markup"):
            ids[k] = tag(doc[k].encode())
            bodies[ids[k]] = doc[k]
        reads = {}
        needed = []
        for k in lanes:
            if k in closed:
                continue
            if k in ("html", "markup"):
                if step not in (4, 9):
                    continue
                raw = get(web, k)
                value = page(raw.decode(), k == "markup")
                reason = "candidate" if candidate(value) else "above"
                reads[k] = {"reason": reason, "page": tag(raw), "at": now()}
                if candidate(value):
                    needed.append(k)
            elif k in channels:
                frame = (
                    IDLE
                    if not step
                    else emit(
                        k,
                        step,
                        stamp // 1000,
                        previous,
                        price,
                        policy != rules,
                        kind == "lost" and step == actual,
                    )
                )
                raw = transmit(web, streams[k], k, frame)
                at = now()
                reason = watches[k].consider(at // 1000, raw)
                reads[k] = {"frame": raw, "at": at, "reason": reason}
                if reason in ("regular", "signal"):
                    needed.append(k)
            elif step in (calendar(first) if k == "calendar" else {2, 6, 10}):
                reads[k] = {"reason": "fixed", "at": now()}
                needed.append(k)
        jobs = {k: pool.submit(cart, ask, product) for k in needed}
        reference = cart(ask, product)
        require(price_of(reference[0]) == reference[1][2], "Invalid reference")
        carts = {k: j.result() for k, j in jobs.items()}
        calls = {}
        for k, (doc_, times) in carts.items():
            require(
                doc_ == reference[0] and times[2] == price_of(doc_), "Unequal quote"
            )
            user, sid = users[k]
            rev = step + 2
            verdict = user.decide(
                sid,
                offer(rev, total=times[2], sku=SKU, until=times[0] // 1000 + 1),
                rev,
                "read-" + str(rev),
            )
            if verdict == "recorded":
                require(times[2] == 90000 and screens.sent[k] is None, "Invalid alert")
                screens.sent[k] = now() - zero
                screens.screens[lanes.index(k)].send("woo_exact", timeout=250)
                stop(k)
            elif k in channels and watches[k].closed:
                stop(k)
            calls[k] = [verdict, now()]
        previous = price
        policy = rules
        rounds.append(
            {
                "step": step,
                "start": start,
                "stamp": stamp,
                "rules": rules,
                "bodies": ids,
                "reads": reads,
                "reference": reference,
                "carts": carts,
                "calls": calls,
                "done": now(),
            }
        )
    for k in channels:
        stop(k)
    wait(zero, 12000)
    after = guest(ask, product)
    require(price_of(after) == 140000, "Bad final quote")
    ask("discovery", op="cancel")
    valid = (actual or planned) * 1000
    if kind == "delivery":
        valid = rounds[actual + 1]["stamp"] - zero
    views = screens.finish(
        start=valid,
        end=(actual or planned) * 1000 + 2000,
        eligible=kind not in ("cancel", "revoke", "paid"),
    )
    return {
        "spec": spec,
        "base": zero,
        "initial": initial,
        "after": after,
        "terms": terms,
        "edit": edit,
        "revoked": revoked,
        "opening": opening,
        "rounds": rounds,
        "screens": views,
        "receipts": {
            k: [[r["sku"], r["total"]] for r in a.receipts()]
            for k, (a, _) in users.items()
        },
    }


def run(probe, follow=False):
    target = PENDING if follow else PROGRESS
    from .runtime import store

    with (
        store(bytecode=True) as ask,
        ExitStack() as outer,
        ThreadPoolExecutor(11) as pool,
    ):
        product = seed(ask)
        web = outer.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), Handler))
        thread = threading.Thread(target=web.serve_forever, daemon=True)
        thread.start()
        outer.callback(thread.join)
        outer.callback(web.shutdown)
        screens = Session(outer)
        data = {"versions": ask("versions"), "trials": [], "bodies": {}}
        for spec in (CASES[13], CASES[15]) if probe else (EXTRA if follow else CASES):
            with TemporaryDirectory(prefix="ow-relay-") as home, ExitStack() as stack:
                row = trial(
                    ask,
                    product,
                    web,
                    pool,
                    screens,
                    Path(home),
                    spec,
                    data["bodies"],
                    stack,
                    follow,
                )
            data["trials"].append(row)
            print(
                spec,
                [v["score"]["outcome"] for v in row["screens"].values()],
                max(r["done"] - row["base"] - r["step"] * 1000 for r in row["rounds"]),
                flush=True,
            )
            screens.screens.append(screens.screens.pop(0))
            if not probe:
                publish(target, compact(data))
        data["orders"] = ask("orders")["count"]
        require(data["orders"] == 0, "Unexpected order")
        if not probe:
            publish(target, compact(data) + b"\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    group = cli.add_mutually_exclusive_group(required=True)
    group.add_argument("--probe", action="store_true")
    group.add_argument("--measure", action="store_true")
    group.add_argument("--follow", action="store_true")
    args = cli.parse_args()
    run(args.probe, args.follow)
