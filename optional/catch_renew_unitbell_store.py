"""An isolated three-unit shop with one reservation and two independent guest carts."""

import json
import os
import select
import socket
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from functools import partial
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_stockbell_store as prior

base = prior.base
ROOT = base.ROOT
need, now, emit = base.need, base.now, base.emit
APP = "optional/catch_renew_unitbell_store.php"
PLAN = "research/catch-renew-unitbell-store-plan.ko.md"
UNITS = {"hold1": 1, "hold2": 2, "hold3": 3, "release": 0}
COMMANDS = (*UNITS, "idle", "queenLow", "queenHigh")


def sources():
    return prior.sources() | {
        k: sha256((ROOT / k).read_bytes()).hexdigest()
        for k in (APP, PLAN, "optional/catch_renew_unitbell_store.py")
    }


def command(reverse: bool):
    cmd = base.command(reverse)
    marker = "optional.catch_renew_cartbell_store"
    need(cmd[2].count(marker) == 1, "Unexpected lab wrapper")
    cmd[2] = cmd[2].replace(marker, "optional.catch_renew_unitbell_store")
    return cmd


def prepare(home):
    prior.prepare_base(home)
    shop = home / "livecross.php"
    # Only modify temporary fixture copies, never WooCommerce.
    for marker, replacement in (
        (
            "$v->set_stock_quantity((int)$available);",
            "$v->set_stock_quantity($sku==='OW-Q'?3:1);",
        ),
        ("'quantity'=>1", "'quantity'=>$in['quantity']"),
        ("$item['quantity']===1", "$item['quantity']===$in['quantity']"),
        (
            "$started=shelf_now();",
            "shelf_need(in_array($in['quantity'],[1,2],true));\n$started=shelf_now();",
        ),
    ):
        prior.inject(shop, marker, replacement)
    marker = "if ($input['op']==='cb_worker')"
    app = (ROOT / APP).read_text().removeprefix("<?php")
    prior.inject(home / "quiet.php", marker, app + "\n" + marker)


def pulse(ask, op, pool, fd):
    if op not in UNITS:
        data = base.write(ask, op)
        emit({"op": op, "at": data["after"], "state": "none", "units": None})
        return data, None
    units = UNITS[op]
    job = pool.submit(ask, "livecross", op="ub_write", units=units)
    while not select.select([fd], [], [], 0.05)[0]:
        if job.done():
            job.result()
            need(select.select([fd], [], [], 0)[0], "Missing FIFO signal")
            break
    event = json.loads(os.read(fd, 256))
    need(
        event.keys() == {"at", "state", "units"} and type(event["at"]) is int,
        "Bad FIFO signal",
    )
    duplicate = units > 0 and event["state"] == "none" and event["units"] is None
    need(
        duplicate
        or (
            event["state"] == ("held" if units else "free")
            and type(event["units"]) is int
            and event["units"] == units
        ),
        "Signal mismatch",
    )
    emit({"op": op, **event})
    return event, job


def finish(op, event, job):
    if job is None:
        return {k: event[k] for k in ("op", "before", "after")}
    result = job.result()
    need(
        result["pulse"] == event and result["before"] <= event["at"] == result["after"],
        "Clock mismatch",
    )
    return {"op": op, "before": result["before"], "after": result["after"]}


def read(worker, *, witness):
    before = now()
    data = base.exchange(worker, "read")
    after = now()
    state = data["value"]
    queries = data["queries"]
    need(
        all(type(state[k]) is int for k in ("stock", "held", "free"))
        and 0 <= state["held"] <= state["stock"]
        and state["free"] == state["stock"] - state["held"],
        "Invalid inventory",
    )
    if witness:
        need(queries == 1, "Expected one SQL query")
        return {"before": before, "after": after, **state, "queries": queries}
    need(
        len(state["totals"]) == 2
        and all(t is None or type(t) is int and t > 0 for t in state["totals"]),
        "Bad totals",
    )
    return {"quoteStart": before, "quoteEnd": after, **state, "queries": queries}


def basket(ask, identity, quantity):
    item = base.guest(partial(ask, quantity=quantity), identity)
    if item["status"] == 201:
        subtotal = item["unit"]
        need(
            subtotal % quantity == 0
            and subtotal + item["shipping"] + item["fee"] == item["cart"],
            "Bad item subtotal",
        )
        item.update(unit=subtotal // quantity, error=None)
    return {"quantity": quantity, **item}


def serve(ask, env, reverse, fd):
    version = ask("versions")
    ids = ask("livecross", op="setup", reverse=reverse)
    init = ask(
        "livecross", op="publish", units={"OW-Q": 97000, "OW-S": 95999}, flag="plain"
    )
    need(init["counts"] == [1, 1, 0], "Initial inventory")
    ticks = 0
    closing = False
    try:
        with ExitStack() as stack, ThreadPoolExecutor(max_workers=2) as pool:
            sql = stack.enter_context(base.reader(env, "witness"))
            seller = stack.enter_context(base.reader(env, "quote"))
            proof = read(sql, witness=True)
            initial = read(seller, witness=False)
            need(
                proof["free"] == initial["free"] == 3
                and initial["stock"] == 3
                and initial["totals"] == [101000, 198000],
                "Initial totals",
            )
            emit(
                {
                    "ready": True,
                    "version": version,
                    "reverse": reverse,
                    "initial": initial,
                }
            )
            while line := sys.stdin.buffer.readline(64):
                need(line.endswith(b"\n"), "Incomplete command")
                op = line[:-1].decode("ascii")
                if op == "close":
                    closing = True
                    break
                need(op in COMMANDS, "Unsupported command")
                event, job = pulse(ask, op, pool, fd)
                # This witness can arrive even before PHP finishes its own shutdown.
                emit(read(sql, witness=True))
                change = finish(op, event, job)
                emit({**change, **read(seller, witness=False)})
                order = (2, 1) if reverse ^ bool(ticks % 2) else (1, 2)
                jobs = {n: pool.submit(basket, ask, ids["OW-Q"], n) for n in order}
                emit([jobs[n].result() for n in (1, 2)])
                ticks += 1
    finally:
        counts = ask("livecross", op="close")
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
        "Isolated offline store required",
    )
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as tmp, patch.object(base, "prepare", prepare):
        home = Path(tmp)
        fifo = home / "unit.fifo"
        os.mkfifo(fifo, 0o600)
        fd = os.open(fifo, os.O_RDWR | os.O_CLOEXEC | os.O_NONBLOCK)
        try:
            with base.shop(home) as (ask, env):
                serve(ask, env, sys.argv[1] == "--reverse", fd)
        finally:
            os.close(fd)


if __name__ == "__main__":
    main()
