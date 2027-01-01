"""Paired WooCommerce rule transitions with distinct local price ceilings."""

import argparse
import hashlib
import random
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.pack_woo import price_package

from .cohort import LANES, ROOT, WORKERS, Client, N, wave, write
from .prices import price, publish, require, stop
from .reader import CEILING, SKU

REPORT = ROOT / "results/woo-mixed.json"
SIZES = (1, 10, 50, 100)
LOW = 89000


def measure(ask, product, readers, workers, size, index):
    rng = random.Random(2016 + index)
    eligible = rng.sample(range(N), size)
    limits = [CEILING if i in eligible else LOW for i in range(N)]
    order = LANES if index % 2 == 0 else LANES[::-1]
    result = {"order": order, "limits": limits}
    with TemporaryDirectory(prefix="ow-mixed-") as folder:
        clients = {
            key: [Client(Path(folder), key, i, limit) for i, limit in enumerate(limits)]
            for key in order
        }
        for step, name in enumerate(("enrollment", "change")):
            if index or step:
                ask("terms", before_coupon=bool(step))
            pair = result[name] = {}
            for key in order:
                trial = wave(
                    ask, product, clients[key], readers, workers, step, rng, mixed=True
                )
                pair[key] = trial
                if step == 0 and key == "direct":
                    sessions = ask("workload", op="session_count", id=product)
                    require(sessions["handles"] == N, "Missing guest sessions")
                    result["handles"] = sessions["handles"]
                for i, row in enumerate(trial["slots"]):
                    if step and key == "estimate" and i not in eligible:
                        require(row is None, "Unexpected cart request")
                        continue
                    require(
                        row["total"] == (90000 if step else 105000)
                        and row["shipping"] == (0 if step else 15000),
                        "Unexpected checkout total",
                    )
        for group in clients.values():
            for client in group:
                client.verify(client.slot in eligible, version=2)
        result["verified_inboxes"] = N * 2
    return result


def run():
    from .runtime import store

    trials = []
    with (
        store(prices=True, bytecode=True) as ask,
        ThreadPoolExecutor(N) as readers,
        ThreadPoolExecutor(WORKERS) as workers,
    ):
        items = [{"sku": f"OW-{i}", "price": 120000 + i} for i in range(N - 1)] + [
            {"sku": SKU, "price": 100000}
        ]
        product = ask("seed", items=items, before_coupon=False)["ids"][SKU]
        price(ask, "activate")
        ticket = publish(ask, [v["sku"] for v in items])
        for op in ("attached", "fresh"):
            ask("workload", op=op, id=product)
        for index, size in enumerate(SIZES + SIZES[::-1]):
            trial = measure(ask, product, readers, workers, size, index)
            trials.append(trial)
            print(
                size,
                [
                    (key, round(row["elapsed_us"] / 1e6, 3))
                    for key, row in trial["change"].items()
                ],
                flush=True,
            )
        stop(ask, ticket)
        orders = ask("orders")["count"]
        require(orders == 0, "Unexpected orders")
        return {
            "trials": trials,
            "readers": N,
            "workers": WORKERS,
            "versions": ask("versions"),
            "orders": orders,
            "plugin_sha256": hashlib.sha256(price_package()).hexdigest(),
            "bytecode": True,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    study = run()
    if args.save:
        write(REPORT, study)
