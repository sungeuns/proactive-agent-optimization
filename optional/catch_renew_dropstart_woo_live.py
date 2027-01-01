"""Bring up one time-filtered guest worker in the existing networkless store."""

import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_dropgate_woo_live as gate
from .woo import runtime


def once(source, old, new):
    if source.count(old) != 1:
        raise ValueError("DropGate source mismatch")
    return source.replace(old, new)


def worker(home):
    source = (gate.HERE / "catch_renew_dropgate_woo_cart.php").read_text()
    prefix, marker, _ = source.partition("while (($command=fgets(STDIN))")
    if not marker:
        raise ValueError("guest worker drift")
    prefix = once(
        prefix,
        "function ow_warm_quote(int $id): array",
        "function ow_warm_quote(int $id,int $at): array",
    )
    prefix = once(prefix, "$begin=ow_warm_now();", "$begin=$at;")
    prefix = once(
        prefix,
        "$amount=(int)$t['total_price'];",
        """$amount=(int)$t['total_price'];
        global $applied;
        gate_assert((int)$t['total_items']===($applied['price']??120000)
            && (int)$t['total_fees']===($applied['fee']??0));""",
    )
    (home / "warm.php").write_text(prefix + "require __DIR__.'/start.php';\n")
    (home / "start.php").write_bytes(
        (gate.HERE / "catch_renew_dropstart_woo_worker.php").read_bytes()
    )
    bootstrap = once(
        (home / "bootstrap.php").read_text(), "stream_get_contents(STDIN)", "'{}'"
    )
    anchor = "if ($role==='store_return')"
    main = home / "worker.php"
    main.write_text(
        once(
            bootstrap,
            anchor,
            "if ($role==='loopquote') require __DIR__.'/warm.php';\n" + anchor,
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
            worker(home),
            "loopquote",
        ]
        with subprocess.Popen(
            args,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            bufsize=1,
            **private,
        ) as proc:

            def send(op, arg):
                proc.stdin.write(json.dumps([op, arg]) + "\n")
                proc.stdin.flush()
                if not gate.select.select([proc.stdout], [], [], 12)[0]:
                    proc.kill()
                    raise TimeoutError("guest clock")
                return json.loads(proc.stdout.readline())

            try:
                if send("quote", None)["amount"] != 120000:
                    raise ValueError("baseline")
                print("ready", flush=True)
                for line in sys.stdin:
                    seq, op, arg = json.loads(line)
                    print(json.dumps([seq, send(op, arg)]), flush=True)
            finally:
                proc.stdin.close()
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            if proc.returncode:
                raise RuntimeError("guest worker")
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
