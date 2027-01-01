"""Disposable, CLI-only WooCommerce fixture. Independent guest per cart."""

import json
import os
import select
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Lock
from unittest.mock import patch

from . import catch_source_shop_run as prior
from .lantern_latch_pulse_http import ROOT, digest, need

PHP = Path(__file__).with_suffix(".php")
SKU = prior.SKU
woo = prior.woo
COUNT = 10
GRANT_SECONDS = 4500


def scripts():
    """Reuse the restricted Source edit and guest quote, allowing the high fee."""
    manager = prior.PHP.read_bytes()
    quote = prior.shop.php()
    fee = b"$rate['price'] === '4000'"
    need(
        manager.count(b"'4000','6000','free'")
        == manager.count(b"$start+90")
        == quote.count(fee)
        == 1
    )
    manager = manager.replace(b"'4000','6000','free'", b"'4000','7000'").replace(
        b"$start+90", b"$start+600"
    )
    quote = quote.replace(fee, b"in_array($rate['price'],['4000','7000'],true)")
    return {"edit": manager, "quote": quote, "export": woo.PHP.read_bytes()}


def sources():
    return {
        "runner": digest(Path(__file__).read_bytes()),
        "worker": digest(PHP.read_bytes()),
        **{name: digest(raw) for name, raw in scripts().items()},
    }


class Worker:
    def __init__(self, site):
        woo._check(site)
        self.buffer = bytearray()
        self.process = subprocess.Popen(
            [*site.php, woo.wp.PHAR, "--skip-packages", "--no-color", "eval-file", PHP],
            cwd=site.site,
            env=site.env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )

    def close(self):
        self.process.stdin.close()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            self.process.wait(timeout=5)
        finally:
            self.process.stdout.close()

    def line(self):
        while b"\n" not in self.buffer:
            ready, _, _ = select.select([self.process.stdout], [], [], 8)
            need(ready)
            raw = os.read(self.process.stdout.fileno(), 8192)
            need(raw and len(self.buffer) + len(raw) < 16384)
            self.buffer.extend(raw)
        line, _, self.buffer = self.buffer.partition(b"\n")
        return bytes(line)

    def call(self, op):
        self.process.stdin.write(op.encode("ascii") + b"\n")
        self.process.stdin.flush()
        row = self.line()
        need(row != b"hold" and self.line() == b"done")
        return json.loads(row)


class Shop:
    """The edit, export, product lookup and control basket use distinct
    processes. Compare real saved // 1000 with observed before publishing.
    The caller can keep clock mismatches in the failure denominator.
    """

    def __init__(self, site, stack):
        self.before = prior.old.command(site, prior.old.COUNT)
        self.after = None
        self.lock = Lock()
        self.workers = Queue()
        self.jobs = stack.enter_context(ThreadPoolExecutor(3))
        self.versions = site.initial
        for name, raw in scripts().items():
            path = site.root / ("signal-" + name + ".php")
            with path.open("xb") as out:
                out.write(raw)
            need(path.read_bytes() == raw)
        pool = []
        for _ in range(COUNT):
            worker = Worker(site)
            stack.callback(worker.close)
            pool.append(worker)
        for worker in pool:
            need(worker.line() == b"ready")
            self.workers.put(worker)

    def _call(self, op):
        worker = self.workers.get(timeout=5)
        try:
            return worker.call(op)
        finally:
            self.workers.put(worker)

    def quote(self):
        """Read a new Woo Store API basket for one unit of the approved SKU."""
        return self._call("quote")

    def save(self, unit, fee):
        need(
            type(unit) is type(fee) is int
            and (unit, fee) in ((95000, 4000), (98000, 4000), (95000, 7000))
        )
        with self.lock:
            edit = self._call(f"{unit} {fee}")
            csv = self.jobs.submit(self._call, "export")
            basket = self.jobs.submit(self.quote)
            products = self.jobs.submit(self._call, "products")
            exported = csv.result()
            observed, prices, _ = prior.source.parse(exported.encode("ascii"))
            cart = basket.result()
            row = products.result()["products"][SKU]
            need(edit["unit"] == unit == cart["unit"] == int(row["price"]))
            need(edit["fee"] == fee == cart["fee"])
            need(
                row["sku"] == SKU
                and row["stock"] is True
                and row["minor"] == 0
                and row["currency"] == cart["currency"] == "KRW"
                and cart["quantity"] == 1
            )
            need(
                edit["until"] == cart["until"]
                and edit["at"] <= cart["at"] <= cart["end"] < edit["until"]
            )
            need(
                prices[SKU] == unit + fee == cart["total"]
                and cart["sku"] == SKU
                and cart["stock"] is True
            )
            return {
                "saved": edit["at"],
                "sale": edit["until"],
                "sku": SKU,
                "unit": unit,
                "fee": fee,
                "csv": exported,
                "observed": observed,
                "cart": cart,
                "product": row,
            }


@contextmanager
def store():
    runtime = prior.old.lab.shop.rt
    unpack = runtime.unpack
    original = runtime.store

    def uncached(*args, **kwargs):
        return original(*args, **(kwargs | {"bytecode": False}))

    def split(dest):
        need(dest.parent == Path("/tmp") and dest.name.startswith("ow-wc-"))
        for suffix in (
            "wp-includes",
            "wp-admin",
            "wp-content/themes",
            "wp-content/plugins/woocommerce",
        ):
            target = Path(tmp) / suffix
            target.mkdir(parents=True)
            link = dest / "wordpress" / suffix
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(target, target_is_directory=True)
        unpack(dest)

    with (
        TemporaryDirectory(dir=ROOT / "artifacts") as tmp,
        patch.object(runtime, "store", uncached),
        patch.object(runtime, "unpack", split),
        prior.old.lab.isolated() as site,
    ):
        woo._check(site)
        cache = Path(tmp) / "bytecode"
        cache.mkdir(mode=0o700)
        site.php.extend(["-d", f"opcache.file_cache={cache}"])
        paths = prior.scripts(site)
        with patch.object(prior.base, "PHP", paths[4000]):
            prior.base.call(site, "edit", "new", *prior.shop.HIGH, *prior.base.NORMAL)
        woo.grant(site, prior.base.SKUS, seconds=GRANT_SECONDS)
        with ExitStack() as stack:
            shop = Shop(site, stack)
            yield shop
        shop.after = prior.old.command(site, prior.old.COUNT)
        need(shop.before == shop.after and not shop.after["orders"])


def smoke():
    def now():
        return time.time_ns() // 1000000

    with store() as shop, ThreadPoolExecutor(44) as pool:
        print(shop.before, shop.versions, flush=True)
        for unit, fee in (
            (95000, 4000),
            (98000, 4000),
            (95000, 4000),
            (95000, 7000),
            (95000, 4000),
        ):
            time.sleep((1015 - now() % 1000) / 1000)
            start = now()
            saved = shop.save(unit, fee)
            done = now()
            need(saved["saved"] // 1000 == saved["observed"])
            results = list(pool.map(lambda _: shop.quote(), range(44)))
            need(
                all(
                    r["total"] == unit + fee and r["until"] == saved["sale"]
                    for r in results
                )
            )
            print(
                [
                    unit,
                    fee,
                    start % 1000,
                    saved["saved"] - start,
                    done - start,
                    now() - done,
                ],
                flush=True,
            )
    print(shop.after, flush=True)


if __name__ == "__main__":
    import sys

    need(sys.argv[1:] == ["--smoke"])
    smoke()
