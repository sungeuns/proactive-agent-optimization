"""Offline burst lab. One hundred synthetic subscriptions, separate guest checkouts."""

import argparse
import hashlib
import json
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from pao.core import Agent
from pao.demo import offer
from tools.pack_woo import price_package
from tools.woo_list import unpack

from .prices import price, publish, require, stop
from .reader import CEILING, SKU
from .workload_estimate import estimate

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "results/woo-cohort.json"
PROGRESS = ROOT / "artifacts/cohort-progress.json"
WORKERS = 6
N = 100
LANES = ("direct", "estimate")


def us():
    return time.monotonic_ns() // 1000


def second():
    return int(time.time())


class Client:
    def __init__(self, folder, lane, slot, ceiling=CEILING):
        self.path = folder / f"{lane}-{slot}.sqlite"
        self.sid = None
        self.slot = slot
        self.lane = lane
        self.ceiling = ceiling
        self.completed = False
        self.last = None

    def due(self, raw, product):
        if self.completed:
            return False
        if self.lane == "direct":
            return True
        snapshot, terms = json.loads(raw)
        rows = unpack(snapshot)
        require(
            len(rows) == N and snapshot["observed"] <= second() < snapshot["until"],
            "Invalid public observation",
        )
        sku, amount, available = rows[product]
        view = {"item": [product, sku, amount, int(available)], "terms": terms}
        predicted = estimate(view)
        changed = self.last != view
        self.last = view
        return self.sid is None or (changed and predicted <= self.ceiling)

    def confirm(self, ask, product, step, origin):
        op = "fresh" if self.lane == "estimate" else "prime" if step == 0 else "resume"
        start = us()
        data = ask(
            "workload",
            id=product,
            op=op,
            **({} if op == "fresh" else {"slot": self.slot}),
        )
        returned = us()
        total = data["quote"]["total"]
        agent = Agent(self.path, second)
        version = step + 1
        doc = offer(version, total=total, sku=SKU, until=second() + 10)
        if step == 0:
            self.sid = agent.propose(
                doc,
                "local",
                approved=True,
                ceiling=self.ceiling,
                kind="price",
                expires=second() + 3600,
            )
        decision = agent.decide(
            self.sid, doc, version, str(version), activate=step == 0
        )
        self.completed = decision == "recorded"
        return {
            "started_us": start - origin,
            "returned_us": returned - origin,
            "done_us": us() - origin,
            "total": total,
            "shipping": data["quote"]["shipping"],
            "sql": data["sql"],
            "cpu_us": data["cpu_us"],
            "dispatches": data["dispatches"],
            "decision": decision,
        }

    def verify(self, won, version=23):
        agent = Agent(self.path, second)
        actual = agent.receipts()
        require(
            len(actual) == int(won) and self.completed == won, "Unexpected inbox count"
        )
        if won:
            require(
                actual[0]["total"] == 90000
                and actual[0]["sku"] == SKU
                and actual[0]["version"] == version,
                "Wrong inbox record",
            )
        else:
            agent.revoke(self.sid)
        require(
            agent.watch(self.sid)["state"] == ("complete" if won else "revoked"),
            "Unfinished watch",
        )


def wave(ask, product, clients, readers, workers, step, rng, *, mixed=False):
    """Synchronize at the seller before acquiring any public state. No retained feed."""
    lane = clients[0].lane
    barrier = threading.Barrier(len(clients) + 1, timeout=20)
    go = threading.Event()
    raw = None
    public = None
    origin = None

    def run(client):
        barrier.wait()
        require(go.wait(30) and origin, "Read not released")
        if not client.due(raw, product):
            return None
        return workers.submit(client.confirm, ask, product, step, origin).result()

    active = [c.slot for c in clients if not c.completed]
    order = list(range(len(clients)))
    rng.shuffle(order)
    pending = {i: readers.submit(run, clients[i]) for i in order}
    barrier.wait()
    origin = us()
    if lane == "estimate":
        response = ask("workload", op="attached", id=product, include_public=True)
        raw = json.dumps(
            [response["public"], response["terms"]], separators=(",", ":")
        ).encode()
        public = {
            key: response[key]
            for key in (
                "sql",
                "cpu_us",
                "dispatches",
                "terms",
                "terms_sql",
                "item",
                "rows_sha256",
            )
        }
    feed = us() - origin if public is not None else 0
    go.set()
    records = [pending[i].result() for i in range(len(clients))]
    elapsed = us() - origin
    values = [r for r in records if r is not None]
    stats = {
        "active": len(active),
        "elapsed_us": elapsed,
        "feed_us": feed,
        "feed": public,
        "bytes": len(raw or b""),
    }
    if mixed:
        return stats | {"slots": records}
    require(
        len(values) in (0, len(clients)), "Expected equivalent, independent requests"
    )
    for key in ("started_us", "returned_us", "done_us", "sql", "cpu_us", "dispatches"):
        stats[key] = [r[key] for r in values]
    for key in ("total", "shipping", "decision"):
        stats[key] = values[0][key] if values else None
        require(all(row[key] == stats[key] for row in values), "Client disagreement")
    return stats


def trial(report, amount, count, save):
    from .runtime import store

    rng = random.Random(1700 + amount)
    with (
        store(prices=True, bytecode=True) as ask,
        TemporaryDirectory(prefix="ow-agents-") as folder,
        ThreadPoolExecutor(count) as readers,
        ThreadPoolExecutor(WORKERS) as workers,
    ):
        items = [{"sku": f"OW-{i}", "price": 120000 + i} for i in range(N - 1)] + [
            {"sku": SKU, "price": 150000}
        ]
        product = ask("seed", items=items, before_coupon=False)["ids"][SKU]
        price(ask, "activate")
        ticket = publish(ask, [v["sku"] for v in items])
        for op in ("attached", "fresh"):
            warm = ask("workload", op=op, id=product)
            require(warm["sql"] > 0, "Warmup failed")
        clients = {
            key: [Client(Path(folder), key, i) for i in range(count)] for key in LANES
        }
        data = {"amount": amount, "versions": ask("versions"), "samples": []}
        report["trials"].append(data)
        for step in range(28):
            if step in (1, 27):
                ask("update", id=product, price=amount if step == 1 else 150000)
            if step == 22:
                ask("terms", before_coupon=True)
            order = LANES[:: 1 if step % 2 == 0 else -1]
            sample = {"step": step, "order": order}
            for name in order:
                stats = wave(ask, product, clients[name], readers, workers, step, rng)
                sample[name] = stats
                if stats["total"] is not None:
                    expected = (
                        140000
                        if step in (0, 27)
                        else 90000
                        if step >= 22 and amount == 100000
                        else amount + 5000
                    )
                    require(stats["total"] == expected, "Unexpected or stale cart")
                if name == "direct" and step == 0:
                    sessions = ask("workload", op="session_count", id=product)
                    require(
                        sessions["handles"] == count and sessions["sessions"] >= count,
                        "Missing independent sessions",
                    )
                    data["enrolled"] = sessions
            data["samples"].append(sample)
            print(
                amount,
                step,
                [
                    (
                        k,
                        len(sample[k]["sql"]),
                        round(sample[k]["elapsed_us"] / 1e6, 2),
                        sample[k]["total"],
                    )
                    for k in LANES
                ],
                flush=True,
            )
            if save:
                write(PROGRESS, report)
        for group in clients.values():
            for client in group:
                client.verify(amount == 100000)
        stop(ask, ticket)
        data["orders"] = ask("orders")["count"]
        require(data["orders"] == 0, "Unexpected orders")
        data["verified_inboxes"] = 2 * count


def write(path, data):
    temp = path.with_suffix(".new")
    temp.write_text(
        json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8"
    )
    temp.replace(path)


def run(count, save):
    report = {
        "workers": WORKERS,
        "readers": count,
        "trials": [],
        "plugin_sha256": hashlib.sha256(price_package()).hexdigest(),
        "bytecode": True,
    }
    for amount in (100000, 99999):
        trial(report, amount, count, save)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    study = run(N, args.save)
    if args.save:
        write(REPORT, study)
