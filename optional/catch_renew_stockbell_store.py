"""One post-return signal, one independent SQL witness, two quotes and a guest basket."""

import json
import os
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

ROOT = base.ROOT
prepare_base = base.prepare
need, now, emit = base.need, base.now, base.emit
APP = "optional/catch_renew_stockbell_store.php"
PLAN = "research/catch-renew-stockbell-store-plan.ko.md"


def sources():
    return base.sources() | {
        k: sha256((ROOT / k).read_bytes()).hexdigest()
        for k in (APP, PLAN, "optional/catch_renew_stockbell_store.py")
    }


def command(reverse: bool):
    cmd = base.command(reverse)
    marker = "optional.catch_renew_cartbell_store"
    need(cmd[2].count(marker) == 1, "Unexpected lab wrapper")
    cmd[2] = cmd[2].replace(marker, "optional.catch_renew_stockbell_store")
    return cmd


def inject(path, marker, addition):
    src = path.read_text()
    need(src.count(marker) == 1, "Unexpected fixture")
    path.write_text(src.replace(marker, addition))


def prepare(home):
    prepare_base(home)
    quiet = home / "quiet.php"
    app = (ROOT / APP).read_text().removeprefix("<?php")
    marker = "if ($input['op']==='cb_worker')"
    inject(quiet, marker, app + "\n" + marker)
    for path, call, state in [
        (quiet, "wc_reserve_stock_for_order($draft);", "held"),
        (home / "livecross.php", "wc_release_stock_for_order($o);", "free"),
    ]:
        inject(path, call, call + f"\nsb_returned(hrtime(true),'{state}');")


def write(ask, op, pool, fd):
    if op not in ("silentHold", "silentRelease"):
        data = base.write(ask, op)
        emit({"op": op, "at": data["after"], "state": "none"})
        return data
    # The isolated PHP process writes to our FIFO before its own JSON reply.
    job = pool.submit(base.write, ask, op)
    while not select.select([fd], [], [], 0.05)[0]:
        if job.done():
            job.result()
            need(select.select([fd], [], [], 0)[0], "Missing stock signal")
            break
    event = json.loads(os.read(fd, 256))
    need(
        event["state"] == ("held" if op == "silentHold" else "free")
        and type(event["at"]) is int,
        "Wrong stock signal",
    )
    emit({"op": op, **event})
    data = job.result()
    need(data["before"] <= event["at"] <= data["after"], "Signal outside write")
    return data


def observe(workers, reverse):
    begin = now()
    probe = base.exchange(workers["held"], "read")
    end = now()
    need(
        type(probe["value"]) is bool and probe["queries"] == 1,
        "Invalid independent reservation read",
    )
    return {
        "held": probe["value"],
        "heldStart": begin,
        "heldEnd": end,
        "heldUs": end - begin,
        "heldQueries": probe["queries"],
        **base.observe(workers, reverse),
    }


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
        with ExitStack() as stack, ThreadPoolExecutor(max_workers=1) as pool:
            workers = {
                k: stack.enter_context(base.reader(env, k))
                for k in ("full", "select", "held")
            }
            initial = observe(workers, reverse)
            need(
                initial["full"] == initial["select"] == 101000
                and initial["refresh"]
                and not initial["held"],
                "Initial state",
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
                need(op in base.COMMANDS, "Unsupported command")
                notice = write(ask, op, pool, fd)
                result = observe(workers, reverse ^ bool(ticks % 2))
                emit({**notice, **result})
                emit(base.guest(ask, ids["OW-Q"]))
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
        fifo = home / "stock.fifo"
        os.mkfifo(fifo, 0o600)
        fd = os.open(fifo, os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            with base.shop(home) as (ask, env):
                serve(ask, env, sys.argv[1] == "--reverse", fd)
        finally:
            os.close(fd)


if __name__ == "__main__":
    main()
