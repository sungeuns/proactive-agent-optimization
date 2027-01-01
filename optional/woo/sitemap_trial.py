"""Rank 100 approved local pages. A directory hint alone never authorizes a display."""

import argparse
import base64
import gzip
import json
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory

from optional.native_trials import now, publish
from pao.core import Agent
from pao.demo import offer
from tools import sitemap_queue as queue
from tools import woo_list

from .fresh import cart
from .prices import price, require
from .probe import ROOT, guest
from .reader import SKU, candidate, price_of
from .receipt_trial import wait
from .screen import Session
from .skill_trial import compact
from .sweep_trial import clock, setup
from .sweep_wire import SKUS, origin, parse, render, response, tag

REPORT = ROOT / "results/sitemap-woo.json"
PROGRESS = ROOT / "artifacts/sitemap-progress.json"
MAPS = ("day", "map", "map_data", "retry")
LANES = ("item", "item_data", *MAPS, "grid", "api")
CASES = tuple(("price", 4 * ((i * 7) % 25) + (i + 2) % 4) for i in range(25))
EXTRA = (
    ("late", 47),
    ("frozen", 47),
    ("busy", 47),
    ("busy", 1),
    ("scheduled", 47),
    ("scheduled", 1),
    ("delivery", 47),
    ("delivery", 1),
    ("fee", 47),
    ("stop", 1),
    ("higher", 1),
)
PLAN = CASES + EXTRA
STEP = 2500
END = STEP * 2


def mapping(raw, day):
    return re.sub(r"(<lastmod>\d{4}-\d\d-\d\d)T[^<]+", r"\1", raw) if day else raw


def maps(raw):
    return {
        path: (*response(mapping(raw, day))[:2], "application/xml")
        for path, day in (("/map", False), ("/day", True))
    }


def snapshot(ask, pool, ids, old_xml):
    start = now()
    native = pool.submit(price, ask, "native", ids=ids)
    xml = pool.submit(ask, "map", ids=ids)
    raw = ask("pages", ids=ids)
    data, entry = native.result(), xml.result()
    require(
        data["status"] == 200 and [p["sku"] for p in raw] == SKUS, "Unknown inventory"
    )
    require([p["schema"]["url"] for p in raw] == entry["links"], "Wrong URL order")
    paths = maps(old_xml or entry["xml"])
    paths["/grid"] = response(render(raw, False), True)
    paths["/api"] = response(woo_list.encode(data["data"]))
    for i, product in enumerate(raw):
        for suffix in ("", "_data"):
            paths[f"/item{suffix}/{i:02}"] = response(
                render([product], bool(suffix)), True
            )
    prices = [int(p["schema"]["offers"][0]["price"]) for p in raw]
    require(
        [int(p["prices"]["price"]) for p in data["data"]] == prices,
        "Catalog disagreement",
    )
    return paths, {
        "start": start,
        "built": now(),
        "sql": [entry["queries"], data["queries"]],
        "origin": base64.b64encode(maps(entry["xml"])["/map"][1]).decode(),
        "prices": prices,
    }


class Client:
    """Measure each client's HTTP body, including conditional revalidations."""

    def __init__(self, port, order, links, ids, lane, bodies):
        self.conn = HTTPConnection("127.0.0.1", port, timeout=4)
        self.cache = {}
        self.lane = lane
        self.order = order
        self.links = [links[i] for i in order]
        self.pairs = list(zip(ids, SKUS, strict=True))
        self.bodies = bodies
        self.http = []
        self.path = "/day" if lane == "day" else "/map"
        if lane in MAPS:
            self.queue = queue.Queue(self.links, self.directory())

    def read(self, path):
        prior = self.cache.get(path)
        headers = {"Accept-Encoding": "gzip"}
        if prior:
            headers["If-None-Match"] = prior
        self.conn.request("GET", path, headers=headers)
        reply = self.conn.getresponse()
        data = reply.read()
        etag = reply.getheader("ETag")
        if reply.status == 304:
            require(prior and prior == etag and not data, "Unknown cache")
            raw = base64.b64decode(self.bodies[etag])
        else:
            require(reply.status == 200 and tag(data) == etag, "Bad body")
            raw = data
            self.bodies[etag] = base64.b64encode(data).decode()
            self.cache[path] = etag
        self.http.append([path, reply.status, len(data), etag])
        return gzip.decompress(raw)

    def directory(self):
        return queue.snapshot(self.read(self.path), queue.scope(self.links))

    def scan(self, step):
        self.http = []
        if self.lane in MAPS:
            plan = self.queue.plan(self.directory(), 1)
            picks = [self.order[n - 1] for n in plan]
        elif self.lane in ("grid", "api"):
            plan, picks = {}, list(range(len(self.order)))
        else:
            plan, picks = {}, self.order[step * 2 : step * 2 + 2]
        prefix = "/item_data" if self.lane.endswith("_data") else "/item"
        jobs = (
            [("/" + self.lane, self.pairs)]
            if len(picks) > 2
            else [(f"{prefix}/{i:02}", [self.pairs[i]]) for i in picks]
        )
        rows = []
        for path, pairs in jobs:
            payload = self.read(path).decode()
            rows.extend(parse(path, payload, pairs, clock(), clock() + 5))
        wanted = [s for _, s, value, stock in rows if stock and candidate(value)]
        require(wanted in ([], [SKU]), "Bad watch target")
        self.plan = plan
        return {
            "http": self.http,
            "picks": picks,
            "why": list(plan.values()),
            "wanted": wanted,
            "at": now(),
        }


def trial(ask, pool, host, screen, ids, home, spec, bodies):
    kind, position = spec
    ask("terms", before_coupon=kind not in ("delivery", "fee"))
    setup(home, 140000)
    book = json.loads((home / "watches").read_bytes())
    agents = {}
    for name in LANES:
        target = home / (name + ".db")
        if not target.exists():
            shutil.copyfile(home / "seed.db", target)
        agents[name] = Agent(target, clock)
    base = (clock() + (4 if kind == "scheduled" else 2)) * 1000
    if kind == "scheduled":
        ask(
            "discovery",
            op="schedule",
            first=base // 1000,
            end=(base + END) // 1000,
            price=100000,
        )
    initial = guest(ask, ids[-1])
    require(price_of(initial) == 140000, "Invalid enrollment")
    before = ask("map", ids=ids)
    links = before["links"]
    order = [(99 - position + i) % 100 for i in range(100)]
    host.edition = clock(), clock() + 5, maps(before["xml"])
    with ExitStack() as stack:
        clients = {}
        for name in LANES:
            clients[name] = Client(host.server_port, order, links, ids, name, bodies)
            stack.callback(clients[name].conn.close)
        registration = {k: c.http for k, c in clients.items()}
        require(now() < base - 320, "Enrollment not ready")
        screen.start(base // 1000, LANES, coverage_ms=END)
        rounds = []
        wait(base)
        if kind != "scheduled":
            ask("update", id=ids[-1], price=100000)
        if kind == "busy":
            for delta in (1, 2, 3):
                # A genuine, but unhelpful price change on three other pages.
                ask(
                    "update",
                    id=ids[order[delta - 1 if position > 2 else delta + 1]],
                    price=159000,
                )
        opened = now() - base
        for step in range(2):
            wait(base, step * STEP)
            if kind == "delivery" and step:
                ask("terms", before_coupon=True)
                opened = now() - base
            frozen = kind == "frozen" or (kind == "late" and step == 0)
            paths, source = snapshot(ask, pool, ids, before["xml"] if frozen else None)
            host.edition = clock(), clock() + 5, paths
            scans = {k: c.scan(step) for k, c in clients.items()}
            if kind == "higher" and not step:
                ask("update", id=ids[-1], price=120000)
            jobs = {
                k: pool.submit(cart, ask, ids[-1])
                for k, r in scans.items()
                if r["wanted"] and agents[k].watch(book[SKU])["state"] == "active"
            }
            reference = cart(ask, ids[-1])
            received = {k: f.result() for k, f in jobs.items()}
            revoked = None
            if kind == "stop" and not step:
                for agent in agents.values():
                    agent.revoke(book[SKU])
                revoked = now()
            decisions = {}
            for k, (doc, ts) in received.items():
                require(doc == reference[0] and price_of(doc) == ts[2], "Wrong buyer")
                v = step + 2
                status = agents[k].decide(
                    book[SKU],
                    offer(v, total=ts[2], sku=SKU, until=(base + END) // 1000),
                    v,
                    "cart-" + str(v),
                )
                decisions[k] = [status, now()]
                if status == "recorded":
                    require(
                        ts[2] == 90000 and screen.sent[k] is None, "Unexpected display"
                    )
                    screen.sent[k] = now() - base
                    screen.screens[LANES.index(k)].send("woo_exact", timeout=480)
            for k in MAPS:
                c = clients[k]
                repeat = (
                    k == "retry" and k in decisions and decisions[k][0] == "ineligible"
                )
                c.queue.confirm(c.plan, c.plan if repeat else ())
            rounds.append(
                {
                    "source": source,
                    "scans": scans,
                    "reference": reference,
                    "received": received,
                    "revoked": revoked,
                    "decisions": decisions,
                    "done": now(),
                }
            )
            require(now() - base < (step + 1) * STEP - 600, "Slow experiment")
        wait(base, END)
        if kind == "scheduled":
            ask("discovery", op="cancel")
        else:
            ask("update", id=ids[-1], price=150000)
        if kind == "busy":
            for i, p in enumerate(source["prices"]):
                if p == 159000:
                    ask("update", id=ids[i], price=150000)
        reset = guest(ask, ids[-1])
        require(price_of(reset) == 140000, "Price not restored")
        screens = screen.finish(
            start=opened, end=END, eligible=kind not in ("stop", "fee", "higher")
        )
        return {
            "case": spec,
            "base": base,
            "start": opened,
            "initial": initial,
            "registration": registration,
            "rounds": rounds,
            "screens": screens,
            "reset": reset,
            "receipts": {
                k: [[r["sku"], r["total"]] for r in a.receipts()]
                for k, a in agents.items()
            },
        }


def run(probe=False):
    from .runtime import store

    with (
        store(bytecode=True) as ask,
        ExitStack() as stack,
        ThreadPoolExecutor(10) as pool,
    ):
        ids = ask(
            "seed",
            items=[{"sku": s, "price": 150000} for s in SKUS],
            before_coupon=True,
        )["ids"]
        ids = [ids[s] for s in SKUS]
        host = stack.enter_context(origin())
        session = Session(stack)
        report = {
            "versions": ask("versions"),
            "ids": ids,
            "links": ask("map", ids=ids)["links"],
            "bodies": {},
            "trials": [],
        }
        for spec in PLAN[:1] + (EXTRA[2], EXTRA[4], EXTRA[6]) if probe else PLAN:
            with TemporaryDirectory(prefix="ow-map-") as tmp:
                row = trial(
                    ask, pool, host, session, ids, Path(tmp), spec, report["bodies"]
                )
            report["trials"].append(row)
            print(
                spec,
                [r["score"]["outcome"] for r in row["screens"].values()],
                max(
                    r["done"] - row["base"] - i * STEP
                    for i, r in enumerate(row["rounds"])
                ),
                flush=True,
            )
            session.screens.append(session.screens.pop(0))
            if not probe:
                publish(PROGRESS, compact(report))
        report["orders"] = ask("orders")["count"]
        require(report["orders"] == 0, "Order placed")
        if not probe:
            publish(PROGRESS, compact(report) + b"\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--probe", action="store_true")
    mode.add_argument("--measure", action="store_true")
    run(cli.parse_args().probe)
