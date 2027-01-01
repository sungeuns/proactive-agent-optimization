"""Fresh WooCommerce guest carts using four isolated CLI OPcache parents."""

import json
import os
import select
import signal
import subprocess
import sys
from contextlib import ExitStack, contextmanager, redirect_stdout
from pathlib import Path
from time import monotonic_ns
from types import SimpleNamespace
from unittest.mock import patch

from tools.sale_times import require, unique

from . import markup_live_woo as live
from .woo import runtime


@contextmanager
def worker(root, env):
    _, _, php = runtime.binaries()
    for setting in (
        "opcache.enable_cli=1",
        "opcache.file_cache_only=0",
        "opcache.file_cache=",
        "opcache.memory_consumption=192",
        "opcache.file_update_protection=0",
        "opcache.revalidate_freq=0",
        "memory_limit=512M",
        "max_execution_time=30",
        "display_errors=stderr",
        "sendmail_path=/bin/false",
        "allow_url_fopen=0",
        "date.timezone=UTC",
    ):
        php.extend(["-d", setting])
    with subprocess.Popen(
        [*php, Path(__file__).with_name("markup_queue.php")],
        cwd=root,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        bufsize=0,
        start_new_session=True,
    ) as proc:

        def read():
            require(select.select([proc.stdout], [], [], 60)[0])
            line = proc.stdout.readline(4096)
            require(line.endswith(b"\n"))
            return json.loads(line, object_pairs_hook=unique)

        def issue(op):
            require(op in ("versions", "cart"))
            line = (op + "\n").encode("ascii")
            require(proc.stdin.write(line) == len(line))
            reply, stats = read(), read()
            require(
                set(stats) == {"hits"}
                and type(stats["hits"]) is int
                and stats["hits"] >= 0
            )
            return reply, stats["hits"]

        try:
            yield issue
            proc.stdin.close()
            require(proc.wait(timeout=5) == 0 and not proc.stdout.read(1))
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait(timeout=5)


class CartPool:
    """Start on the first shared batch so the gate charges all setup costs."""

    def __init__(self):
        self.batches = 0

    @contextmanager
    def scope(self, root, env):
        with ExitStack() as stack:
            self.open_worker = lambda: stack.enter_context(worker(root, env))
            self.boot = root / "markup-queue-boot.php"
            try:
                yield
            finally:
                del self.open_worker

    def start(self, pool):
        start = monotonic_ns()
        # Same bootstrap and hooks as the file-based reference. Each child
        # takes its fixed command from the parent instead of consuming stdin.
        source = (runtime.HERE / "bootstrap.php").read_text()
        marker = "stream_get_contents(STDIN)"
        require(source.count(marker) == 1 and "markup_live.php" in source)
        with self.boot.open("x") as dst:
            dst.write(source.replace(marker, "$owInput"))
        self.workers = [self.open_worker() for _ in range(4)]
        warm = [pool.submit(issue, "versions") for issue in self.workers]
        responses = [job.result() for job in warm]
        require(
            all(
                v == responses[0][0] and v["woocommerce"] == "11.4.1"
                for v, _ in responses
            )
        )
        self.warm = [hits for _, hits in responses]
        self.hits = self.warm.copy()
        self.startup_us = (monotonic_ns() - start) // 1000

    def carts(self, state, pool):
        if not self.batches:
            self.start(pool)
        jobs = [pool.submit(issue, "cart") for issue in self.workers]
        carts = []
        for index, job in enumerate(jobs):
            cart, hits = job.result()
            require(hits > self.hits[index])
            self.hits[index] = hits
            carts.append(live.checked_cart(cart, state))
        self.batches += 1
        return carts

    def stats(self):
        return {
            "startup_us": self.startup_us,
            "warm_hits": self.warm,
            "final_hits": self.hits,
            "batches": self.batches,
        }


@contextmanager
def shop(shared):
    # Earlier measurements pin the store's exact source. Interpose only on the
    # disposable launcher's local name during setup, never on subprocess.run.
    # The captured environment is scoped to this store and never serialized.
    config = []

    def launch(argv, *, check=False, **options):
        result = subprocess.run(argv, check=check, **options)
        if argv[-2:] == [runtime.HERE / "bootstrap.php", "activate"]:
            root = options["cwd"]
            require(not config and options["env"]["OW_LAB"] == str(root))
            config.append((root, options["env"].copy()))
        return result

    launcher = SimpleNamespace(
        run=launch,
        Popen=subprocess.Popen,
        PIPE=subprocess.PIPE,
        DEVNULL=subprocess.DEVNULL,
        TimeoutExpired=subprocess.TimeoutExpired,
    )
    with ExitStack() as stack:
        with patch.object(runtime, "subprocess", launcher):
            ask, ids, _ = stack.enter_context(live.native.shop())
        require(ids[live.SKU] == live.PID and len(config) == 1)
        with shared.scope(*config.pop()):
            yield ask


def main():
    require(len(sys.argv) == 1)
    shared = CartPool()
    with (
        redirect_stdout(sys.stderr),
        patch.object(live.native, "ROLE", live.ROLE + live.native.ROLE),
        shop(shared) as ask,
    ):
        live.serve(ask, sys.stdin.buffer, sys.__stdout__.buffer, shared=shared)


if __name__ == "__main__":
    main()
