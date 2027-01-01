"""Isolate one writer and one guest verifier in the same disposable WooCommerce store."""

import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Lock
from unittest.mock import patch

from . import catch_renew_dropgate_woo_live as gate
from . import catch_renew_dropstart_woo_live as lab
from .catch_renew_firstpage_live import worker
from .woo import runtime


def install(home):
    main = worker(home)
    p = home / "burst.php"
    mark = "if ($key===$id) $saved=gate_now();"
    p.write_text(
        lab.once(
            p.read_text(),
            mark,
            r"""
            $at=gate_now();
            if ($key===$id) $saved=$at;
            fwrite(STDOUT,json_encode(['event'=>[count($changes),$at,...$changes[count($changes)-1]]],JSON_THROW_ON_ERROR)."\n");
            fflush(STDOUT);
    """,
        )
    )
    return main


def run(home):
    private = {}
    database = runtime.database

    @contextmanager
    def share(dest, base, exe, env):
        with database(dest, base, exe, env) as key:
            private.update(
                cwd=dest,
                env=env
                | {
                    "OW_DB_PASS": key,
                    "OW_SALT": secrets.token_hex(48),
                    "OW_LAB": str(dest),
                },
            )
            yield key

    with patch.object(runtime, "database", share), gate.lab.store(home) as (ask, _):
        gate.install(home)
        if ask("clerk", op="setup") != {"OW-D": 10} or ask(
            "clerk", op="initialize"
        ) != [0, 0]:
            raise ValueError("bad initial conditions")
        args = [
            *runtime.binaries()[2],
            "-d",
            "allow_url_fopen=0",
            "-d",
            "memory_limit=512M",
            "-d",
            "display_errors=stderr",
            "-d",
            "sendmail_path=/bin/false",
            install(home),
            "loopquote",
        ]

        @contextmanager
        def process():
            with subprocess.Popen(
                args,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
                bufsize=1,
                **private,
            ) as p:
                try:
                    yield p
                finally:
                    p.stdin.close()
                    try:
                        p.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        p.kill()
                        p.wait()
                if p.returncode:
                    raise RuntimeError("worker failure")

        lock = Lock()

        def emit(data):
            with lock:
                print(json.dumps(data), flush=True)

        def request(p, op, arg):
            p.stdin.write(json.dumps([op, arg]) + "\n")
            p.stdin.flush()
            while True:
                row = json.loads(p.stdout.readline())
                if "event" not in row:
                    return row
                emit(row)

        def edit(arg):
            result = request(writer, "batch", arg)
            del result["changes"]
            emit({"batch": result})

        with process() as writer, process() as guest, ThreadPoolExecutor(1) as pool:
            if request(guest, "quote", None)["amount"] != 120000:
                raise ValueError("baseline")
            emit({"ready": True})
            pending = None
            for line in sys.stdin:
                op, arg = json.loads(line)
                if op == "batch":
                    if pending:
                        pending.result()
                    pending = pool.submit(edit, arg)
                elif op == "cart":
                    emit({"arm": arg, "quote": request(guest, "quote", None)})
                else:
                    raise ValueError("command")
            if pending:
                pending.result()
        if ask("clerk", op="close") != [0, 0, 0]:
            raise ValueError("store residue")


if __name__ == "__main__":
    if (
        gate.HERE != Path("/lab/optional")
        or socket.if_nameindex() != [(1, "lo")]
        or Path("/home").exists()
        or len(sys.argv) != 1
    ):
        raise SystemExit(1)
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp))
