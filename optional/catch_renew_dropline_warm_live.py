"""One warm Store API process, isolated from the cold PHP writers and cart oracle."""

import json
import os
import secrets
import select
import socket
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from .catch_renew_dropline_woo_live import HERE, install, lab
from .woo import runtime


@contextmanager
def guest(home, dest, env):
    bootstrap = (home / "bootstrap.php").read_text()
    tag = "if ($role==='store_return')"
    if bootstrap.count(tag) != 1 or bootstrap.count("stream_get_contents(STDIN)") != 1:
        raise ValueError("bootstrap drift")
    (home / "warm.php").write_bytes(
        (HERE / "catch_renew_dropline_warm.php").read_bytes()
    )
    main = home / "worker.php"
    main.write_text(
        bootstrap.replace("stream_get_contents(STDIN)", "'{}'").replace(
            tag, "if ($role==='loopquote') require __DIR__.'/warm.php';\n" + tag
        )
    )
    php = runtime.binaries()[2]
    args = [
        *php,
        "-d",
        "allow_url_fopen=0",
        "-d",
        "memory_limit=512M",
        "-d",
        "display_errors=stderr",
        "-d",
        "sendmail_path=/bin/false",
        main,
        "loopquote",
    ]
    with subprocess.Popen(
        args,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        cwd=dest,
        env=env,
        text=True,
        bufsize=1,
    ) as proc:

        def cart():
            proc.stdin.write("cart\n")
            proc.stdin.flush()
            if not select.select([proc.stdout], [], [], 12)[0]:
                proc.kill()
                raise RuntimeError("local quote timeout")
            return json.loads(proc.stdout.readline())

        try:
            if cart()["amount"] != 120000 or cart()["amount"] != 120000:
                raise ValueError("Unexpected guest baseline")
            yield cart
        finally:
            try:
                proc.stdin.close()
                proc.wait(timeout=10)
            except (BrokenPipeError, subprocess.TimeoutExpired):
                proc.kill()
                proc.wait()
        if proc.returncode:
            raise ValueError("local guest stopped")


def run(home):
    database = runtime.database
    private = {}

    @contextmanager
    def share(dest, base, exe, env):
        with database(dest, base, exe, env) as key:
            private.update(
                dest=dest,
                env=env
                | {
                    "OW_DB_PASS": key,
                    "OW_SALT": secrets.token_hex(48),
                    "OW_LAB": str(dest),
                },
            )
            yield key

    with patch.object(runtime, "database", share), lab.store(home) as (ask, _):
        install(home)
        if ask("clerk", op="setup") != {"OW-D": 10}:
            raise ValueError("unexpected shop")
        write = threading.Lock()
        with (
            guest(home, **private) as cart,
            ThreadPoolExecutor(1) as edits,
            ThreadPoolExecutor(1) as carts,
            ThreadPoolExecutor(4) as reads,
        ):

            def serve(seq, op, price):
                try:
                    if op == "quote" and price is None:
                        result = cart()
                    elif op == "quote" and price == "oracle":
                        c = ask("clerk", op="cart", sku="OW-D")
                        t = c["result"]
                        if (
                            c["status"] != 201
                            or t["total_shipping"] is not None
                            or t["total_tax"] != "0"
                            or t["total_fees"] != "0"
                            or t["total_items"] != t["total_price"]
                        ):
                            raise ValueError
                        result = {
                            "begin": c["begin"],
                            "end": c["end"],
                            "amount": int(t["total_price"]),
                        }
                    elif op in ("read", "save"):
                        result = ask("clerk", op=op, amount=price)
                    else:
                        raise ValueError
                except (
                    RuntimeError,
                    OSError,
                    TypeError,
                    KeyError,
                    ValueError,
                    subprocess.SubprocessError,
                ):
                    result = None
                with write:
                    print(json.dumps([seq, result]), flush=True)

            print("ready", flush=True)
            for line in sys.stdin:
                seq, op, x = json.loads(line)
                pool = (
                    edits
                    if op == "save"
                    else (carts if op == "quote" and x is None else reads)
                )
                pool.submit(serve, seq, op, x)
        if ask("clerk", op="close") != [0, 0, 0]:
            raise RuntimeError("unexpected store residue")


if __name__ == "__main__":
    if not (
        HERE == Path("/lab/optional")
        and socket.if_nameindex() == [(1, "lo")]
        and not Path("/home").exists()
        and len(sys.argv) == 1
    ):
        raise SystemExit(1)
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp))
