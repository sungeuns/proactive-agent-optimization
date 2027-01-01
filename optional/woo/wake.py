"""One exclusively local, synthetic page per path. Live callbacks never call a model."""

import argparse
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing, contextmanager
from email.utils import formatdate
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import wake_service
from optional.native_trials import now, publish
from pao.core import Agent
from pao.demo import offer
from tools.refresh_clock import header, plan, public_ttl, read_hint

from .buyer import setup
from .fresh import cart
from .fresh_origin import process
from .prices import require
from .probe import ROOT, guest, seed
from .reader import SKU, candidate, page, price_of
from .receipt_trial import wait
from .screen import Session
from .skill_trial import compact
from .sweep_trial import clock
from .sweep_wire import tag

REPORT = ROOT / "results/wake-woo.json"
PROGRESS = ROOT / "artifacts/wake-progress.json"
LANES = ("fixed", "fixed_data", "edge", "edge_data", "wide", "retry", "copy", "often")
CASES = tuple(("normal", s, s) for s in (9, 3, 6, 2, 7, 10, 4, 8, 5)) + (
    ("earlier", 9, 4),
    ("earlier", 10, 7),
    ("later", 3, 7),
    ("later", 6, 9),
    ("added", None, 6),
    ("added", None, 3),
    ("cancel", 4, None),
    ("stop", 5, 5),
    ("fee", 6, 6),
    ("delivery", 3, 3),
    ("delivery", 7, 7),
)
HORIZON = 13000
OFFSET = 150


def source(key, fragment, date, terms):
    bound = 2 if key == "often" else 5 if key.startswith(("fixed", "edge")) else 13
    permitted = terms if key.startswith("edge") or key in ("wide", "retry") else []
    ttl = public_ttl(date, bound, permitted)
    text = fragment["markup" if key.endswith("_data") else "html"]
    if key == "copy" and terms and terms[0] > date:
        text += f'<time datetime="{iso(terms[0])}">Sale begins {iso(terms[0])}</time>'
    return text, header(ttl)


def iso(epoch):
    from datetime import datetime, timezone

    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def decide(key, raw, stamp, request, deadline, remaining, state):
    """Only public response fields and local policy reach the wake decision."""
    from datetime import datetime

    if not remaining or state in ("recorded", "inactive"):
        return None
    delay = read_hint(
        request["control"],
        request["date"],
        request["age"],
        request["sent"],
        request["received"],
    )
    if key == "copy":
        found = re.findall(
            r'<time datetime="([0-9TZ:-]{20})">Sale begins \1</time>', raw
        )
        if found:
            (value,) = found
            delay = max(
                0,
                int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())
                * 1000
                - request["received"],
            )
    if key == "retry" and state == "ineligible":
        delay = max(0, (request["received"] // 1000 + 1) * 1000 - request["received"])
    result = plan(delay, request["received"], stamp, 100, 13000, deadline, remaining)
    if result["status"] != "recheck_only":
        return None
    at = ((result["at_ms"] + 999) // 1000) * 1000 + OFFSET
    return at if at < deadline else None


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def log_message(self, *args):
        pass

    def do_GET(self):
        date, terms, fragment = self.server.current
        if self.headers.get(
            "Host"
        ) != f"127.0.0.1:{self.server.server_port}" or self.path not in {
            "/" + k for k in LANES
        }:
            self.send_error(404)
            return
        text, policy = source(self.path[1:], fragment, date, terms)
        body = text.encode()
        key = tag(body)
        matched = self.headers.get("If-None-Match") == key
        self.send_response_only(304 if matched else 200)
        self.send_header("Date", formatdate(date, usegmt=True))
        self.send_header("ETag", key)
        self.send_header("Cache-Control", policy)
        if not matched:
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if not matched:
            self.wfile.write(body)


@contextmanager
def origin():
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as host:
        thread = threading.Thread(target=host.serve_forever, daemon=True)
        thread.start()
        try:
            yield host
        finally:
            host.shutdown()
            thread.join()


def read(conn, key, prior, bodies):
    sent = now()
    conn.request("GET", "/" + key, headers={"If-None-Match": prior} if prior else {})
    response = conn.getresponse()
    body = response.read()
    received = now()
    etag = response.getheader("ETag")
    if response.status == 304:
        require(prior == etag and not body, "Cache conflict")
    else:
        require(
            response.status == 200 and tag(body) == etag, "Wrong HTTP representation"
        )
        bodies[etag] = body.decode()
    value = page(bodies[etag], key.endswith("_data"))
    return {
        "sent": sent,
        "received": received,
        "status": response.status,
        "bytes": len(body),
        "tag": etag,
        "date": response.getheader("Date"),
        "control": response.getheader("Cache-Control"),
        "age": response.getheader("Age", "0"),
        "price": value,
    }


def set_sale(ask, origin, offset):
    if offset is None:
        ask("discovery", op="cancel")
        return []
    first = origin + offset
    ask("discovery", op="schedule", first=first, end=first + 3, price=100000)
    stored = ask("discovery", op="scheduled_terms")
    require(
        stored == {"sku": SKU, "price": 100000, "first": first, "end": first + 3},
        "Unexpected store schedule",
    )
    return [stored["first"], stored["end"]]


def delivery(ask, at):
    wait(at)
    start = now()
    ask("terms", before_coupon=True)
    return [start, now()]


def trial(ask, product, web, service, pool, screens, root, spec, bodies):
    kind, planned, actual = spec
    ask("terms", before_coupon=kind not in ("delivery", "fee"))
    initial = guest(ask, product)
    require(price_of(initial) == 140000, "Wrong initial quote")
    users = {}
    for k in LANES:
        folder = root / k
        folder.mkdir(mode=0o700)
        setup(folder, 140000)
        sid = (folder / "id").read_text()
        agent = Agent(folder / "watch.db", clock)
        require(agent.watch(sid)["state"] == "active", "No watch")
        users[k] = (agent, sid)
    epoch = clock() + 2
    base = epoch * 1000
    terms = set_sale(ask, epoch, planned)
    first = terms
    require(now() < base - 380, "Too late to warm")
    screens.start(epoch, LANES, coverage_ms=HORIZON)
    adjustment = revoked = shipping = None
    if kind == "delivery":
        shipping = pool.submit(delivery, ask, base + actual * 1000 + 875)
    schedule = dict.fromkeys(LANES, base + OFFSET)
    budgets = {k: 6 if k == "often" else 2 for k in LANES}
    tags = {}
    rows = []
    with closing(HTTPConnection("127.0.0.1", web.server_port, timeout=3)) as conn:
        while schedule:
            due = min(schedule.values())
            lanes = [k for k, t in schedule.items() if t == due]
            wake = None
            if rows:
                wake = wake_service.wake(service, due)
            else:
                wait(due)
            began = now()
            fragment = ask("discovery", op="snapshot")
            issued = now()
            require(began // 1000 == issued // 1000, "Price read crossed a second")
            web.current = issued // 1000, terms, fragment
            readings = {}
            for k in lanes:
                del schedule[k]
                readings[k] = read(conn, k, tags.get(k), bodies)
                tags[k] = readings[k]["tag"]
                budgets[k] -= int(bool(rows))
            wanted = [k for k, r in readings.items() if candidate(r["price"])]
            jobs = {k: pool.submit(cart, ask, product) for k in wanted}
            ref = cart(ask, product)
            require(price_of(ref[0]) == ref[1][2], "Bad reference")
            carts = {k: j.result() for k, j in jobs.items()}
            calls = {}
            for k, r in readings.items():
                outcome = "above"
                if k in carts:
                    raw, ts = carts[k]
                    require(
                        raw == ref[0] and price_of(raw) == ts[2], "Buyer quote mismatch"
                    )
                    user, sid = users[k]
                    revision = 2 + len(rows)
                    outcome = user.decide(
                        sid,
                        offer(revision, total=ts[2], sku=SKU, until=ts[0] // 1000 + 2),
                        revision,
                        "check-" + str(revision),
                    )
                    if outcome == "recorded":
                        require(
                            ts[2] == 90000 and screens.sent[k] is None,
                            "Unexpected display",
                        )
                        screens.sent[k] = now() - base
                        screens.screens[LANES.index(k)].send("woo_exact", timeout=360)
                stamp = now()
                next_time = decide(
                    k, bodies[r["tag"]], stamp, r, base + HORIZON, budgets[k], outcome
                )
                calls[k] = {"state": outcome, "stamp": stamp, "next": next_time}
                if next_time:
                    schedule[k] = next_time
            rows.append(
                {
                    "due": due,
                    "wake": wake,
                    "began": began,
                    "issued": issued,
                    "fragment": {
                        k: tag(fragment[k].encode()) for k in ("html", "markup")
                    },
                    "readings": readings,
                    "reference": ref,
                    "carts": carts,
                    "calls": calls,
                }
            )
            for kind_ in ("html", "markup"):
                bodies[tag(fragment[kind_].encode())] = fragment[kind_]
            if len(rows) == 1:
                if kind == "stop" or actual != planned:
                    wait(base + 900)
                if kind == "stop":
                    for user, sid in users.values():
                        user.revoke(sid)
                    revoked = now()
                    schedule.clear()
                if actual != planned:
                    terms = set_sale(ask, epoch, actual)
                    adjustment = now()
    change = shipping.result() if shipping else None
    wait(base, HORIZON)
    reset = guest(ask, product)
    require(price_of(reset) == 140000, "Sale did not expire")
    ask("discovery", op="cancel")
    start = change[1] - base if change else (actual or planned) * 1000
    end = (actual or planned) * 1000 + 3000
    result = screens.finish(
        start=start, end=end, eligible=kind not in ("stop", "fee", "cancel")
    )
    return {
        "spec": spec,
        "base": base,
        "before": first,
        "final": terms,
        "adjusted": adjustment,
        "initial": initial,
        "revoked": revoked,
        "shipping": change,
        "reset": reset,
        "rounds": rows,
        "screens": result,
        "receipts": {
            k: [[r["sku"], r["total"]] for r in a.receipts()]
            for k, (a, _) in users.items()
        },
    }


def run(short=False):
    from .runtime import store

    with (
        store(bytecode=True) as ask,
        ExitStack() as stack,
        ThreadPoolExecutor(10) as pool,
    ):
        sku = seed(ask)
        server = stack.enter_context(origin())
        session = Session(stack)
        worker = stack.enter_context(process(wake_service.command()))
        ready = wake_service.read(worker)
        require(ready["ready"], "Clock worker not ready")
        report = {
            "versions": ask("versions")
            | {"node": ready["node"], "openclaw": "2026.12.12"},
            "bodies": {},
            "trials": [],
        }
        for spec in (CASES[3], CASES[-2]) if short else CASES:
            with TemporaryDirectory(prefix="ow-wake-") as home:
                row = trial(
                    ask,
                    sku,
                    server,
                    worker,
                    pool,
                    session,
                    Path(home),
                    spec,
                    report["bodies"],
                )
            report["trials"].append(row)
            print(
                spec,
                [v["score"]["outcome"] for v in row["screens"].values()],
                [r["due"] - row["base"] for r in row["rounds"]],
                flush=True,
            )
            session.screens.append(session.screens.pop(0))
            if not short:
                publish(PROGRESS, compact(report))
        report["orders"] = ask("orders")["count"]
        require(report["orders"] == 0, "Unexpected orders")
        if not short:
            publish(PROGRESS, compact(report) + b"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--probe", action="store_true")
    action.add_argument("--measure", action="store_true")
    run(parser.parse_args().probe)
