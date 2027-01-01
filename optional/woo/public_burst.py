"""Three-worker seller-side queue, in front of a disposable WooCommerce process.

All clients have the same public scope. Only work that has not started can be
shared. Each request has a fresh TCP connection and receives the entire body.
"""

import argparse
import asyncio
import hashlib
import json
import math
import secrets
import time
from concurrent.futures import ThreadPoolExecutor

from tools.pack_woo import price_package
from tools.woo_list import unpack

from .prices import price, publish, require, stop
from .probe import ROOT, guest
from .reader import SKU, price_of

REPORT = ROOT / "results/woo-public-burst.json"
READERS = 100
WORKERS = 3
DELAYS = {"direct": None, "waiting": 0, "gather50": 50}
WINDOWS = (1000, 3000, 10000, 30000)


def encode(body):
    return json.dumps(body, sort_keys=True, separators=(",", ":")).encode()


def clock():
    return time.monotonic_ns() // 1000


def epoch():
    return time.time_ns() // 1000


def acquire(ask, item):
    return ask("workload", op="attached", id=item, include_public=True)


def body_of(row):
    return {"public": row["public"], "terms": row["terms"]}


def check_body(body, expected):
    doc = body["public"]
    require(
        len(unpack(doc)) == 100
        and doc["market"] == "lab-kr"
        and doc["until"] - doc["observed"] == 30
        and doc["items"] == expected["items"]
        and body["terms"] == expected["terms"]
        and set(body) == {"public", "terms"},
        "Listing or settings disagree",
    )


class Waiting:
    """A single fixture, seller, currency, market and public selection per run."""

    def __init__(self, mode, read, executor, origin):
        self.delay = DELAYS[mode]
        self.read = read
        self.workers = asyncio.Semaphore(WORKERS)
        self.executor = executor
        self.origin = origin
        self.pending = None
        self.jobs = []

    async def request(self):
        arrived = clock() - self.origin
        task = self.pending
        if task is None:
            task = asyncio.create_task(self.process())
            if self.delay is not None:
                self.pending = task
        # Cancelling one caller must not cancel a shared seller operation.
        job, raw = await asyncio.shield(task)
        return arrived, job, raw

    async def process(self):
        try:
            if self.delay:
                await asyncio.sleep(self.delay / 1000)
            async with self.workers:
                # Seal admission before reading the store. A late arrival will
                # recheck the source, even when this response is still in flight.
                self.pending = None
                job = len(self.jobs)
                record = {"start_us": clock() - self.origin}
                self.jobs.append(record)
                row = await asyncio.get_running_loop().run_in_executor(
                    self.executor, self.read
                )
                raw = encode(body_of(row))
                record.update(
                    finish_us=clock() - self.origin,
                    cpu_us=row["cpu_us"],
                    sql=row["sql"],
                    observed=row["public"]["observed"],
                    until=row["public"]["until"],
                    sha256=hashlib.sha256(raw).hexdigest(),
                    size=len(raw),
                )
                return job, raw
        finally:
            if self.pending is asyncio.current_task():
                self.pending = None


def header(job, arrived, size):
    return (
        "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
        "Cache-Control: private, no-store\r\nConnection: close\r\n"
        f"X-Lab-Job: {job}\r\nX-Lab-Arrival: {arrived}\r\n"
        f"Content-Length: {size}\r\n\r\n"
    ).encode()


async def sweep(read, expected, mode, spread):
    # The unpredictable path stays inside this process. No arbitrary URLs or inputs.
    path = secrets.token_hex(16)
    request = None
    loopback = "127.0.0.1"
    connections = 0

    async def respond(reader, writer):
        nonlocal connections
        if connections >= READERS:
            writer.close()
            return
        connections += 1
        try:
            msg = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
            if msg != request:
                return
            arrived, job, raw = await seller.request()
            writer.write(header(job, arrived, len(raw)) + raw)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    async def client(index):
        offset = index * spread * 1000 // (READERS - 1)
        await asyncio.sleep(max(0, origin + offset - clock()) / 1e6)
        sent = clock() - origin
        reader, writer = await asyncio.open_connection(loopback, port)
        try:
            writer.write(request)
            await writer.drain()
            head = await reader.readuntil(b"\r\n\r\n")
            raw = await reader.read()
            job = int(head.split(b"X-Lab-Job: ")[1].split(b"\r")[0])
            arrival = int(head.split(b"X-Lab-Arrival: ")[1].split(b"\r")[0])
            require(head == header(job, arrival, len(raw)), "Unexpected headers")
            body = json.loads(raw)
            check_body(body, expected)
            digest = hashlib.sha256(raw).hexdigest()
            done = clock() - origin
            age = epoch() - body["public"]["observed"] * 1_000_000
            require(0 <= age < 30_000_000, "Expired or future snapshot")
            return {
                "due_us": offset,
                "sent_us": sent,
                "arrived_us": arrival,
                "done_us": done,
                "age_us": age,
                "job": job,
                "sha256": digest,
            }
        finally:
            writer.close()
            await writer.wait_closed()

    with ThreadPoolExecutor(WORKERS) as pool:
        async with await asyncio.start_server(
            respond, loopback, 0, backlog=160, limit=1024
        ) as server:
            port = server.sockets[0].getsockname()[1]
            request = (
                f"GET /{path} HTTP/1.1\r\nHost: {loopback}:{port}\r\n"
                "Accept: application/json\r\nConnection: close\r\n\r\n"
            ).encode()
            origin = clock() + 100000
            zero = epoch() + origin - clock()
            seller = Waiting(mode, read, pool, origin)
            clients = await asyncio.wait_for(
                asyncio.gather(*(client(i) for i in range(READERS))), 240
            )
    trial = {
        "mode": mode,
        "spread_ms": spread,
        "epoch_us": zero,
        "jobs": seller.jobs,
        "requests": clients,
    }
    trial["summary"] = summarize(trial)
    return trial


def summarize(trial):
    clients, jobs = trial["requests"], trial["jobs"]
    for client in clients:
        job = jobs[client["job"]]
        require(
            client["arrived_us"] <= job["start_us"]
            and job["finish_us"] <= client["done_us"]
            and client["sha256"] == job["sha256"],
            "Unexpected reuse or body mismatch",
        )
    latency = sorted(c["done_us"] - c["sent_us"] for c in clients)
    return {
        "calls": len(jobs),
        "sql": sum(j["sql"] for j in jobs),
        "cpu_us": sum(j["cpu_us"] for j in jobs),
        "bytes": sum(jobs[c["job"]]["size"] for c in clients),
        "p50_us": latency[math.ceil(len(latency) * 0.50) - 1],
        "p95_us": latency[math.ceil(len(latency) * 0.95) - 1],
        "max_us": latency[-1],
        "max_age_us": max(c["age_us"] for c in clients),
        "max_queue_us": max(
            jobs[c["job"]]["start_us"] - c["arrived_us"] for c in clients
        ),
        "before_ms": {
            str(window): sum(c["done_us"] < window * 1000 for c in clients)
            for window in WINDOWS
        },
    }


def collect(extra):
    from .runtime import store

    package = price_package()
    with store(prices=True, bytecode=True) as ask:
        items = [{"sku": f"OW-{i}", "price": 120000 + i} for i in range(99)]
        items.append({"sku": SKU, "price": 100000})
        ids = ask("seed", items=items, before_coupon=False)["ids"]
        item = ids[SKU]
        price(ask, "activate")
        ticket = publish(ask, [p["sku"] for p in items])
        trials = []
        catalog = [[ids[r["sku"]], r["sku"], r["price"], 1] for r in items]
        forward = tuple(DELAYS)
        backward = forward[::-1]
        plan = (
            [(0, True, backward), (2000, False, forward), (20000, False, backward)]
            if extra
            else [(0, False, forward), (2000, True, backward)]
        )
        for spread, before, order in plan:
            ask("terms", before_coupon=before)
            public = {
                "items": catalog,
                "terms": {"minimum": 100000, "fee": 15000, "before_coupon": before},
            }
            quote = price_of(guest(ask, item))
            require(quote == (90000 if before else 105000), "Unexpected control cart")
            check_body(body_of(acquire(ask, item)), public)
            for mode in order:
                print("Starting", spread, mode, flush=True)
                record = asyncio.run(
                    sweep(lambda: acquire(ask, item), public, mode, spread)
                )
                trials.append(
                    record | {"terms": public["terms"], "control_total": quote}
                )
                print(record["summary"], flush=True)
            require(quote == price_of(guest(ask, item)), "Cart changed mid-wave")
        stop(ask, ticket)
        require(price(ask, "read")["status"] == 404, "Listing did not stop")
        orders = ask("orders")["count"]
        require(orders == 0 and package == price_package(), "Unexpected lab change")
        return {
            "trials": trials,
            "catalog": catalog,
            "workers": WORKERS,
            "readers": READERS,
            "orders": orders,
            "versions": ask("versions"),
            "plugin_sha256": hashlib.sha256(package).hexdigest(),
        }


def run():
    first = collect(False)
    second = collect(True)
    trials = first.pop("trials") + second.pop("trials")
    require(first == second, "Unmatched stores")
    return first | {"trials": trials}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--save", action="store_true")
    args = p.parse_args()
    data = run()
    if args.save:
        REPORT.write_bytes(encode(data) + b"\n")
