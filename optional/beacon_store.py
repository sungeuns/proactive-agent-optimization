"""Ephemeral, private edit counters for the Swift synthetic shop."""

import json
import os
import shutil
import stat
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import launch_kit, swift
from tools.sale_times import require, unique

from . import swift_faults, swift_store
from .woo import runtime

SOURCE = Path(__file__).with_name("beacon_hooks.php")


def snapshot(path):
    """Read one old or new complete inode. Never default a failed read to zero."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        meta = os.fstat(fd)
        require(
            stat.S_ISREG(meta.st_mode)
            and stat.S_IMODE(meta.st_mode) == 0o600
            and meta.st_uid == os.getuid()
            and 0 < meta.st_size <= 96
        )
        raw = os.read(fd, 97)
        require(len(raw) == meta.st_size)
    finally:
        os.close(fd)
    counters = json.loads(raw, object_pairs_hook=unique)
    require(type(counters) is dict and set(counters) == {"product", "shipping"})
    require(all(type(v) is int and 0 <= v < 2**63 for v in counters.values()))
    return counters


def enroll(root):
    folder = root / "beacon"
    folder.mkdir(mode=0o700)
    (folder / "writer.lock").touch(mode=0o600, exist_ok=False)
    path = folder / "state.json"
    with os.fdopen(
        os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb"
    ) as out:
        out.write(b'{"product":0,"shipping":0}')
    return lambda: snapshot(path)


@contextmanager
def store(cart, folder, lanes):
    unpack = runtime.unpack
    fixture = swift_store.wire_store.fixture
    installed = []

    def install(dest):
        unpack(dest)
        plugins = dest / "wordpress/wp-content/mu-plugins"
        plugins.mkdir(exist_ok=True)
        shutil.copyfile(SOURCE, plugins / SOURCE.name)
        installed.append(dest)

    with (
        patch.object(runtime, "unpack", install),
        patch.object(fixture, "ROUTE", swift_faults.STOCK + fixture.ROUTE),
        swift_store.store(cart, folder, lanes) as resources,
    ):
        (root,) = installed
        peek = enroll(root)
        yield (*resources, peek)


def smoke():
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        folder = Path(tmp)
        cart = folder / "cart.php"
        cart.write_bytes(launch_kit.cart_only())
        with store(cart, folder, ("batch",)) as (
            call,
            read,
            command,
            _key,
            servers,
            peek,
        ):

            def verify(label, product, shipping):
                actual = peek()
                print(label, actual, flush=True)
                require(actual == {"product": product, "shipping": shipping})

            verify("initial", 0, 0)
            start = int(time.time()) - 1

            def sale():
                require(
                    command("sale", start=start, end=start + 90, unit=97500)["on_sale"]
                )

            sale()
            verify("sale", 1, 0)
            sale()
            verify("same", 2, 0)
            server = servers["batch"]
            policy = {"item": [11, "LEAD-B", 100000], "shipping": 2500}
            fetch = swift.c.HTTPS(swift.c.LAB, server.lab)
            require(swift.native.launch.product(fetch, policy)["unit"] == 97500)
            values, proof, _, codes = swift.quote(
                fetch, policy, lambda: None, swift.post
            )
            require(
                values == [97500, 2500, 0, 100000]
                and codes == [200, 201]
                and proof["unit"] == 97500
            )
            require(read(True)["on_sale"])
            call("cart:11")
            verify("cart", 2, 0)
            call(("seller", "dearer"))
            verify("dearer", 2, 1)
            call(("seller", "cheaper"))
            verify("cheaper", 2, 2)
            require(not command("reset")["on_sale"])
            verify("reset", 3, 2)
            sale()
            verify("new", 4, 2)
            require(command("swift_stock")["available"] is False)
            verify("stock", 5, 2)
            before = time.perf_counter_ns()
            for _ in range(1000):
                require(peek() == {"product": 5, "shipping": 2})
            print(
                "mean_peek_us", round((time.perf_counter_ns() - before) / 1_000_000, 2)
            )


if __name__ == "__main__":
    smoke()
