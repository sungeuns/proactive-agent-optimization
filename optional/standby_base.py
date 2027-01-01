"""Compare PHP bytecode reuse with a new WordPress bootstrap per guest quote."""

import argparse
import json
import math
import select
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from itertools import permutations
from pathlib import Path
from queue import Queue
from statistics import median
from threading import Barrier
from time import perf_counter_ns

from tools.sale_times import require, unique

from . import rung_store as fixture
from . import stamp_screen
from .fold import digest
from .woo import runtime as wc

PLAN = fixture.PLAN.with_name("standby-base-plan.ko.md")
OUT = fixture.OUT.with_name("standby-base.json")
PIN = "a19179a73bc0961c1c3db5eccfb7f17b9c08005bff8bc754169617501de54ffd"
STEPS = (0, 1, 2, 8, 13, 14)
ITEMS = ("gain", "price", "late", "restock")
MODES = ("off", "file", "shared")
ORDERS = tuple(permutations(MODES))


def _elapsed(start):
    return round((perf_counter_ns() - start) / 1e6, 3)


def _php(shared):
    _, _, php = wc.binaries()
    for option in (
        "opcache.enable_cli=" + str(int(shared)),
        "memory_limit=512M",
        "max_execution_time=30",
        "display_errors=stderr",
        "sendmail_path=/bin/false",
        "allow_url_fopen=0",
        "date.timezone=UTC",
    ):
        php.extend(["-d", option])
    return php


@contextmanager
def _worker(runtime, boot):
    command = [*_php(True), Path(__file__).with_suffix(".php"), boot]
    with subprocess.Popen(
        command,
        cwd=runtime["root"],
        env=runtime["env"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        bufsize=0,
    ) as proc:

        def read():
            require(select.select([proc.stdout], [], [], 60)[0])
            return json.loads(proc.stdout.readline(4096), object_pairs_hook=unique)

        def query(item):
            proc.stdin.write((item + "\n").encode("ascii"))
            return read(), read()

        try:
            yield query
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=65)
            except subprocess.TimeoutExpired:
                proc.kill()
                raise
            require(proc.returncode == 0)


@contextmanager
def shared_pool(runtime):
    """Four PHP parents share bytecode with fresh children in a stamp_screen lab."""
    start = perf_counter_ns()
    require(wc.HERE.name.startswith("ow-voucher-"))
    source = (wc.HERE / "bootstrap.php").read_text()
    marker = "stream_get_contents(STDIN)"
    require(source.count(marker) == 1 and "'stamp_one'" in source)
    with (
        tempfile.NamedTemporaryFile(
            mode="w", prefix="standby-", suffix=".php", dir=wc.HERE
        ) as boot,
        ExitStack() as stack,
    ):
        # Pipe framing is the sole change to the temporary bootstrap.
        boot.write(source.replace(marker, "$owInput"))
        boot.flush()
        workers = [stack.enter_context(_worker(runtime, boot.name)) for _ in range(4)]
        with ThreadPoolExecutor(4) as pool:
            warm = list(pool.map(lambda call: call("versions"), workers))
        require(all(v == warm[0][0] and s["scripts"] > 0 for v, s in warm))
        free = Queue()
        for index in range(len(workers)):
            free.put(index)

        def quote(sku):
            require(sku in fixture.lab.SKUS)
            index = free.get()
            try:
                cart, state = workers[index](sku)
                require(state["hits"] > quote.stats[index]["hits"])
                quote.stats[index] = state
                return cart
            finally:
                free.put(index)

        quote.stats = [s for _, s in warm]
        quote.startup = {
            "ms": _elapsed(start),
            "versions": warm[0][0],
            "parents": quote.stats.copy(),
        }
        yield quote


def _uncached(runtime, sku):
    require(sku in fixture.lab.SKUS)
    raw = subprocess.check_output(
        [*_php(False), wc.HERE / "bootstrap.php", "stamp_one"],
        input=json.dumps({"sku": sku}).encode(),
        cwd=runtime["root"],
        env=runtime["env"],
        timeout=60,
    )
    return json.loads(raw, object_pairs_hook=unique)


def _batch(pool, quote, items):
    ready = Barrier(len(items))

    def call(sku):
        ready.wait(timeout=30)
        start = perf_counter_ns()
        cart = quote(sku)
        return [start, perf_counter_ns(), cart]

    return list(pool.map(call, items))


def _files(runtime):
    sizes = [p.stat().st_size for p in (runtime["root"] / "opcache").rglob("*.bin")]
    return {"count": len(sizes), "bytes": sum(sizes)}


def session(swapped):
    mapping = fixture.roles(swapped)
    items = [mapping[role] for role in ITEMS]
    with (
        stamp_screen.store(fixture) as (ask, _, runtime),
        shared_pool(runtime) as shared,
        ThreadPoolExecutor(4) as pool,
    ):
        results = {
            "roles": mapping,
            "versions": ask("versions"),
            "startup": shared.startup,
            "filesBefore": _files(runtime),
            "steps": [],
        }
        methods = {
            "file": lambda sku: ask("stamp_one", sku=sku),
            "off": lambda sku: _uncached(runtime, sku),
            "shared": shared,
        }
        for i, order in zip(STEPS, ORDERS[::-1] if swapped else ORDERS, strict=True):
            require(ask("rung_edit", **fixture.config(i, mapping)) == {"applied": True})
            trials = []
            for mode in order:
                solo = _batch(pool, methods[mode], items[:1])
                group = _batch(pool, methods[mode], items)
                trials.append([mode, solo, group])
            results["steps"].append([i, trials, shared.stats.copy()])
        results["filesAfter"] = _files(runtime)
        results["orders"] = ask("orders")["count"]
        return results


def _expected(i, role, sku):
    if role == "restock" and i in (1, 8):
        return {
            "rows": [[sku, None, None, None]],
            "rejected": [[sku, 400, "woocommerce_rest_product_out_of_stock"]],
        }
    if role == "price":
        price, fee = 9699 if i == 2 else 9700, 301
    else:
        price = (
            (9001 if role == "late" else 9501) if i == 13 else 9700 + (role == "late")
        )
        fee = {1: 300, 2: 299, 8: 0}.get(i, 301)
    return {"rows": [[sku, str(price), str(price + fee), str(fee)]], "rejected": []}


def _stats(states):
    require(len(states) == 4)
    for state in states:
        require(
            state["full"] is False
            and all(
                type(state[key]) is int and state[key] >= 0
                for key in ("hits", "scripts", "used")
            )
            and state["used"] > 0
            and state["scripts"] > 0
        )


def _pairs(times):
    differences = [
        file - shared
        for file, shared in zip(times["file"], times["shared"], strict=True)
    ]
    return {
        "firstFileMinusSharedMs": [round(x, 3) for x in differences[:: len(STEPS)]],
        "sharedFaster": sum(x > 0 for x in differences),
        "pairs": len(differences),
    }


def check(data):
    require(data["plan"] == digest(PLAN) and len(data["stores"]) == 2)
    elapsed = {key: {mode: [] for mode in MODES} for key in ("solo", "four")}
    total = {mode: [] for mode in MODES}
    previous = 0
    for swapped, shop in enumerate(data["stores"]):
        roles = fixture.roles(bool(swapped))
        start = shop["startup"]
        versions = shop["versions"]
        require(shop["roles"] == roles and shop["orders"] == 0)
        require(versions == start["versions"] == data["stores"][0]["versions"])
        require(
            versions["wordpress"] == "7.2"
            and versions["woocommerce"] == "11.4.1"
            and versions["timezone"] == "Asia/Seoul"
        )
        require(math.isfinite(start["ms"]) and start["ms"] > 0)
        for key in ("count", "bytes"):
            require(0 < shop["filesBefore"][key] <= shop["filesAfter"][key])
        parents = start["parents"]
        _stats(parents)
        cumulative = {"file": 0, "off": 0, "shared": start["ms"]}
        orders = ORDERS[::-1] if swapped else ORDERS
        for (i, trials, states), step, order in zip(
            shop["steps"], STEPS, orders, strict=True
        ):
            require(i == step)
            _stats(states)
            require(
                all(a["hits"] < b["hits"] for a, b in zip(parents, states, strict=True))
            )
            parents = states
            for (mode, solo, group), expected in zip(trials, order, strict=True):
                require(mode == expected)
                for key, calls, items in (
                    ("solo", solo, ITEMS[:1]),
                    ("four", group, ITEMS),
                ):
                    for (a, b, cart), role in zip(calls, items, strict=True):
                        require(type(a) is int and type(b) is int and previous < a < b)
                        require(cart == _expected(i, role, roles[role]))
                    starts, stops, _ = zip(*calls, strict=True)
                    require(max(starts) < min(stops))
                    ms = (max(stops) - min(starts)) / 1e6
                    previous = max(stops)
                    elapsed[key][mode].append(ms)
                    cumulative[mode] += ms
        for mode in MODES:
            total[mode].append(round(cumulative[mode], 3))
    return {
        "medianMaxMs": {
            key: {
                mode: [round(median(ms), 3), round(max(ms), 3)]
                for mode, ms in times.items()
            }
            for key, times in elapsed.items()
        },
        "cumulativeMsByShop": total,
        "paired": {key: _pairs(times) for key, times in elapsed.items()},
        "sharedStartupMs": [shop["startup"]["ms"] for shop in data["stores"]],
        "sharedCacheBytes": [
            [
                sum(parent["used"] for parent in state)
                for state in (shop["startup"]["parents"], shop["steps"][-1][2])
            ]
            for shop in data["stores"]
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    if args.measure:
        require(not OUT.exists())
        data = {"plan": digest(PLAN), "stores": [session(False), session(True)]}
        check(data)
        with OUT.open("x") as f:
            json.dump(data, f, separators=(",", ":"))
            f.write("\n")
    require(args.measure or digest(OUT) == PIN)
    print(digest(OUT), check(json.loads(OUT.read_bytes(), object_pairs_hook=unique)))


if __name__ == "__main__":
    main()
