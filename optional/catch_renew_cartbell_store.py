"""Interactive, synthetic, private WooCommerce. Two independent long-lived PHP readers."""

import json
import os
import secrets
import select
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack, contextmanager
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_quietbell_store_capture as lab
from . import catch_renew_quietbell_store_live as live

ROOT = lab.ROOT
RUNTIME = live.shop.runtime
COMMANDS = (
    "idle",
    "queenLow",
    "queenHigh",
    "feeOn",
    "feeOff",
    "silentHold",
    "silentRelease",
    "freightOn",
    "freightOff",
    "rename",
)
APP = "optional/catch_renew_cartbell_store.php"
SELECT = "optional/catch_renew_quietbell_store_select.php"


def sources():
    paths = [
        *lab.FILES,
        "optional/catch_renew_cartbell_store.py",
        APP,
        SELECT,
        "research/catch-renew-cartbell-store-plan.ko.md",
    ]
    return {k: sha256((ROOT / k).read_bytes()).hexdigest() for k in paths}


def need(ok, message):
    if not ok:
        raise ValueError(message)


def command(reverse: bool):
    need(type(reverse) is bool, "Expected an order flag")
    path = ROOT / lab.SCRIPT
    script = path.read_text()
    old = "optional.catch_renew_crossing_woo_live"
    need(script.count(old) == 1, "Unknown offline wrapper")
    return [
        "/bin/sh",
        "-c",
        script.replace(old, "optional.catch_renew_cartbell_store"),
        str(path),
        "--reverse" if reverse else "--first",
    ]


def now():
    return time.monotonic_ns() // 1000


def emit(message):
    print(json.dumps(message, separators=(",", ":")), flush=True)


def prepare(home):
    live.prepare(home)
    php = home / "bootstrap.php"
    code = php.read_text()
    marker = "stream_get_contents(STDIN)"
    need(code.count(marker) == 1, "Unknown lab bootstrap")
    php.write_text(code.replace(marker, "fgets(STDIN,8192)"))
    with (home / "quiet.php").open("a") as out:
        for name in (SELECT, APP):
            out.write((ROOT / name).read_text().removeprefix("<?php"))


@contextmanager
def shop(home):
    prepare(home)
    current = RUNTIME.database
    env = {}

    @contextmanager
    def capture(dest, base, exe, settings):
        with current(dest, base, exe, settings) as secret:
            env.update(
                settings,
                OW_DB_PASS=secret,
                OW_LAB=str(dest),
                OW_SALT=secrets.token_hex(48),
            )
            yield secret

    with (
        patch.object(RUNTIME, "HERE", home),
        patch.object(RUNTIME, "database", capture),
        RUNTIME.store(bytecode=True) as ask,
    ):
        yield ask, env


def exchange(worker, command):
    need(worker.poll() is None, "Reader exited")
    worker.stdin.write(command + "\n")
    worker.stdin.flush()
    need(select.select([worker.stdout], [], [], 20)[0], "Reader timed out")
    line = worker.stdout.readline(2048)
    need(line.endswith("\n"), "Reader returned no result")
    return json.loads(line)


@contextmanager
def reader(env, mode):
    php = RUNTIME.binaries()[-1]
    args = [
        *php,
        "-d",
        "memory_limit=512M",
        "-d",
        "allow_url_fopen=0",
        "-d",
        "sendmail_path=/bin/false",
        "-d",
        "display_errors=stderr",
        "-d",
        "date.timezone=UTC",
        RUNTIME.HERE / "bootstrap.php",
        "livecross",
    ]
    with subprocess.Popen(
        args,
        cwd=env["OW_LAB"],
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as process:
        try:
            hello = exchange(process, json.dumps({"op": "cb_worker", "mode": mode}))
            need(hello == {"ready": mode}, "Reader did not start")
            yield process
            need(exchange(process, "close") == {"closed": mode}, "Reader did not stop")
            need(process.wait(timeout=5) == 0, "Reader cleanup failed")
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def observe(workers, reverse):
    order = ("select", "full") if reverse else ("full", "select")
    result = {}
    for mode in order:
        start = now()
        receipt = exchange(workers[mode], "read")
        end = now()
        amount, changed = receipt["value"]
        need(amount is None or type(amount) is int and amount > 0, "Bad total")
        need(type(changed) is bool, "Bad refresh flag")
        result[mode] = amount
        result[mode + "Start"] = start
        result[mode + "End"] = end
        result[mode + "Us"] = end - start
        result[mode + "Queries"] = receipt["queries"]
        if mode == "select":
            result["refresh"] = changed
    return result


def write(ask, op):
    if op == "idle":
        start = now()
        while (end := now()) == start:
            pass
        return {"op": op, "before": start, "after": end, "native": False, "hooks": 0}
    r = ask("livecross", op="cb_write", command=op)
    return {
        "op": op,
        "before": r["start"] // 1000,
        "after": r["end"] // 1000,
        "native": r["native"],
        "hooks": len(r["events"]),
    }


def guest(ask, identity):
    begin = now()
    data = ask("livecross", op="cart", sku="OW-Q", zone="04524")
    finish = now()
    if data["status"] == 201:
        need(
            data["id"] == identity
            and data["sku"] == "OW-Q"
            and data["variation"]
            == [
                {
                    "attribute": "size",
                    "raw_attribute": "attribute_size",
                    "value": "queen",
                }
            ],
            "Wrong cart option",
        )
    else:
        need(
            data["status"] == 400
            and data["error"] == "woocommerce_rest_product_partially_out_of_stock",
            "Unexpected cart error",
        )
    return {
        "cart": data.get("total"),
        "cartStart": begin,
        "cartEnd": finish,
        "status": data["status"],
        **{k: data[k] for k in ("unit", "shipping", "fee", "error") if k in data},
    }


def serve(ask, env, reverse):
    version = ask("versions")
    ids = ask("livecross", op="setup", reverse=reverse)
    init = ask(
        "livecross", op="publish", units={"OW-Q": 97000, "OW-S": 95999}, flag="plain"
    )
    need(init["counts"] == [1, 1, 0], "Initial inventory")
    ticks = 0
    closing = False
    try:
        with ExitStack() as stack:
            workers = {
                k: stack.enter_context(reader(env, k)) for k in ("full", "select")
            }
            initial = observe(workers, reverse)
            need(
                initial["full"] == initial["select"] == 101000 and initial["refresh"],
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
                need(op in COMMANDS, "Unsupported offline command")
                notice = write(ask, op)
                result = observe(workers, reverse ^ bool(ticks % 2))
                emit({**notice, **result})
                emit(guest(ask, ids["OW-Q"]))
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
    with tempfile.TemporaryDirectory() as tmp, shop(Path(tmp)) as (ask, env):
        serve(ask, env, sys.argv[1] == "--reverse")


if __name__ == "__main__":
    main()
