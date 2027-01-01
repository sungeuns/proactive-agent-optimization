"""Synthetic shared and separate variation stock, paired with fresh anonymous carts."""

import json
import os
import re
import select
import socket
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_cartbell_store as base

ROOT, need, now, emit = base.ROOT, base.need, base.now, base.emit
prepare_base = base.prepare
APP = "optional/catch_renew_twinbell_store.php"
PLAN = "research/catch-renew-twinbell-store-plan.ko.md"
EXTRACT = "tools/offerwatch_renew_twinbell_woo.php"
SKUS = ("OW-Q", "OW-S")
CARTS = 3


def sources():
    return base.sources() | {
        k: sha256((ROOT / k).read_bytes()).hexdigest()
        for k in (APP, PLAN, EXTRACT, "optional/catch_renew_twinbell_store.py")
    }


def command(reverse: bool):
    cmd = base.command(reverse)
    marker = "optional.catch_renew_cartbell_store"
    need(cmd[2].count(marker) == 1, "Unexpected wrapper")
    cmd[2] = cmd[2].replace(marker, "optional.catch_renew_twinbell_store")
    return cmd


def prepare(home):
    prepare_base(home)
    path = home / "quiet.php"
    src = path.read_text()
    marker = "if ($input['op']==='cb_worker')"
    need(src.count(marker) == 1, "Unexpected fixture")
    app = (ROOT / APP).read_text().removeprefix("<?php")
    path.write_text(src.replace(marker, app + "\n" + marker))


def pair(value, limit):
    return (
        type(value) is list
        and len(value) == 2
        and all(type(n) is int and 0 <= n <= limit for n in value)
    )


def unique(pairs):
    result = dict(pairs)
    need(len(result) == len(pairs), "Duplicate key")
    return result


def parse(raw):
    args = json.loads(raw.decode("ascii"), object_pairs_hook=unique)
    need(
        type(args) is dict and set(args) == {"pool", "stock", "hold", "unit", "orders"},
        "Expected stock scenario",
    )
    pool, stock, hold, unit, orders = (
        args[k] for k in ("pool", "stock", "hold", "unit", "orders")
    )
    need(
        pool in ("shared", "separate", "mixed")
        and type(stock) is int
        and 1 <= stock <= 8,
        "Invalid pool",
    )
    need(
        pair(hold, stock) and (pool != "shared" or sum(hold) <= stock),
        "Invalid reservation",
    )
    need(type(unit) is int and unit in (96000, 97000), "Invalid unit")
    need(
        type(orders) is list
        and 1 <= len(orders) <= 32
        and all(pair(order, 99) and sum(order) > 0 for order in orders),
        "Invalid baskets",
    )
    return args


def request(worker, data):
    need(worker.poll() is None, "Reader exited")
    start = now()
    worker.stdin.write(json.dumps(data, separators=(",", ":")) + "\n")
    worker.stdin.flush()
    need(select.select([worker.stdout], [], [], 25)[0], "Read timeout")
    line = worker.stdout.readline(524288)
    end = now()
    need(line.endswith("\n"), "Missing worker result")
    return json.loads(line, object_pairs_hook=unique)["value"], start, end


def read(worker, name):
    value, start, end = request(worker, {})
    if name == "seller":
        need(
            type(value) is dict and set(value) == {"relation", "items"},
            "Unexpected seller keys",
        )
        need(
            [x["sku"] for x in value["items"]] == list(SKUS)
            and all(set(x) == {"sku", "unit", "left"} for x in value["items"]),
            "Unexpected seller fields",
        )
    else:
        rows = [value] if name == "html" else value
        need(
            type(rows) is list and len(rows) == (1 if name == "html" else 2),
            "Unexpected public fields",
        )
        for raw in rows:
            need(
                type(raw) is str and 0 < len(raw.encode()) <= 65536,
                "Invalid public response",
            )
            public = raw.replace("\\/", "/").replace(
                '"is_password_protected":false', ""
            )
            need(
                not re.search(
                    r"(?i)nonce|cookie|password|token|@|/tmp/|/home/|authorization|https?://(?!offerwatch[.]invalid/)",
                    public,
                ),
                "Unexpected personal data",
            )
    return {name: value, name + "Start": start, name + "End": end}


def baskets(worker, orders, reverse):
    results = []
    for qty in orders:
        value, start, end = request(worker, {"qty": qty, "reverse": reverse})
        need(value["qty"] == qty and type(value["valid"]) is bool, "Basket order")
        results.append({**value, "cartStart": start, "cartEnd": end})
    return results


def serve(ask, env, reverse):
    version = ask("versions")
    ids = ask("livecross", op="setup", reverse=reverse)
    ask("livecross", op="publish", units={sku: 97000 for sku in SKUS}, flag="plain")
    need(ask("livecross", op="tb_setup") == [2, 2, 0], "Initial store")
    ticks = 0
    closing = False
    try:
        with ExitStack() as stack, ThreadPoolExecutor(max_workers=CARTS) as pool:

            def worker(mode):
                return stack.enter_context(base.reader(env, "tb_" + mode))

            writer = worker("write")
            readers = {k: worker(k) for k in ("html", "api", "seller")}
            carts = [worker("cart") for _ in range(CARTS)]
            emit({"ready": True, "reverse": reverse, "version": version, "ids": ids})
            while line := sys.stdin.buffer.readline(8192):
                need(line.endswith(b"\n"), "Incomplete request")
                if line.strip() in (b"close", b'"close"'):
                    closing = True
                    break
                settings = parse(line)
                orders = settings.pop("orders")
                data, before, after = request(writer, settings)
                result = {**data, "before": before, "after": after}
                reads = [pool.submit(read, v, k) for k, v in readers.items()]
                for task in reads:
                    result.update(task.result())
                jobs = [
                    pool.submit(baskets, w, orders[i::CARTS], reverse)
                    for i, w in enumerate(carts)
                ]
                results = [j.result() for j in jobs]
                result["carts"] = [
                    results[i % CARTS][i // CARTS] for i in range(len(orders))
                ]
                emit(result)
                ticks += 1
    finally:
        counts = ask("livecross", op="tb_close")
        need(counts == [0, 0, 0], "Draft or reservation remains")
    if closing:
        emit({"closed": True, "counts": counts, "ticks": ticks})


def main():
    need(
        sys.argv[1:] in (["--first"], ["--reverse"])
        and ROOT == Path("/lab")
        and Path.cwd() == ROOT
        and not Path("/home").exists()
        and not Path("/run/user").exists()
        and socket.if_nameindex() == [(1, "lo")],
        "Isolated shop required",
    )
    os.umask(0o077)
    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.object(base, "prepare", prepare),
        base.shop(Path(tmp)) as (ask, env),
    ):
        serve(ask, env, sys.argv[1] == "--reverse")


if __name__ == "__main__":
    main()
