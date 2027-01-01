"""Verify opt-in, cold starts and per-parent cart isolation without WordPress."""

import io
import json
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from threading import Barrier
from unittest.mock import Mock, patch

from optional import markup_queue_woo as lab
from tests import test_markup_live_woo as base
from tests.test_markup_origin_woo import QUOTE, QuoteShop

SHARED = {"op": "shared", "n": 4}


def drive(ask, shared, *commands):
    src = io.BytesIO(b"".join(json.dumps(c).encode() + b"\n" for c in commands))
    dst = io.BytesIO()
    lab.live.serve(ask, src, dst, shared=shared)
    return [json.loads(row) for row in dst.getvalue().splitlines()]


class QueueWooTests(unittest.TestCase):
    def test_launcher_restored_before_processing_and_after_failure(self):
        original = lab.runtime.subprocess
        shared = lab.CartPool()
        root = Path("/tmp/ow-wc-test")

        @contextmanager
        def setup():
            self.assertIsNot(lab.runtime.subprocess, original)
            lab.runtime.subprocess.run(
                [lab.runtime.HERE / "bootstrap.php", "activate"],
                env={"OW_LAB": str(root)},
                cwd=root,
            )
            yield "ask", {"LEAD-B": 11}, None

        with (
            patch.object(lab.live.native, "shop", setup),
            patch.object(lab, "subprocess", Mock()),
        ):
            with lab.shop(shared) as ask:
                self.assertIs(lab.runtime.subprocess, original)
                self.assertEqual(ask, "ask")
                self.assertEqual(shared.boot.parent, root)
            self.assertFalse(hasattr(shared, "open_worker"))
            lab.subprocess.run.side_effect = ValueError
            with self.assertRaises(ValueError), lab.shop(shared):
                self.fail("Setup failure was ignored")
            self.assertIs(lab.runtime.subprocess, original)

    def test_shared_is_opt_in_and_bounded(self):
        with self.assertRaises(ValueError):
            base.run(QuoteShop(), base.SET, SHARED)
        for value in [None, 0, 1, 3, 5, True, 4.0]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                drive(QuoteShop(), lab.CartPool(), base.SET, SHARED | {"n": value})
        with self.assertRaises(ValueError):
            drive(QuoteShop(), lab.CartPool(), SHARED)
        with self.assertRaises(ValueError):
            drive(QuoteShop(), lab.CartPool(), base.SET, SHARED | {"sku": "LEAD-B"})

    def test_regular_quotes_and_carts_never_start_the_pool(self):
        pool = lab.CartPool()
        _, _, cart, end = drive(
            QuoteShop(), pool, base.SET, QUOTE, base.CART, base.STOP
        )
        self.assertEqual(cart["first"], 1)
        self.assertEqual(end, {"cartCount": 1, "orders": 0, "quoteCount": 1})
        self.assertEqual(pool.batches, 0)

    @contextmanager
    def pool(self, shop, *, fail=None):
        pool = lab.CartPool()
        barrier = Barrier(4, timeout=5)
        history = []

        @contextmanager
        def worker(root, env):
            self.assertEqual(env, {"test": True})
            self.assertNotIn("stream_get_contents(STDIN)", pool.boot.read_text())
            calls = []
            history.append(calls)
            index = len(history) - 1

            def query(op):
                calls.append(op)
                barrier.wait()
                if op == "versions":
                    return {
                        "woocommerce": "11.4.1",
                        "test": fail == "version" and index == 2,
                    }, 0
                self.assertEqual(op, "cart")
                data = shop("lead_woo", op="cart", id=11)
                if fail == "stale" and index == 2:
                    data["shipping"] = 9999
                return data, 0 if fail == "hits" and index == 2 else len(calls)

            try:
                yield query
            finally:
                calls.append("close")

        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(lab.runtime, "HERE", Path(folder)),
            patch.object(lab, "worker", worker),
        ):
            (Path(folder) / "bootstrap.php").write_text(
                "markup_live.php stream_get_contents(STDIN)"
            )
            with pool.scope(Path(folder), {"test": True}):
                self.assertEqual(history, [])
                yield pool, history
            self.assertFalse(hasattr(pool, "open_worker"))

    def test_every_batch_rechecks_all_four_parents(self):
        shop = QuoteShop()
        with self.pool(shop) as (pool, history):
            _, probe, _, first, _, second, third, stop = drive(
                shop,
                pool,
                base.SET,
                base.CART,
                QUOTE,
                SHARED,
                base.SET | {"shipping": 2500},
                SHARED,
                base.CART,
                base.STOP,
            )
        self.assertEqual(history, [["versions", "cart", "cart", "close"]] * 4)
        self.assertEqual(
            [r["first"] for r in [probe, first, second, third]], [1, 2, 6, 10]
        )
        self.assertEqual(first["carts"], probe["carts"] * 4)
        self.assertEqual(second["carts"], third["carts"] * 4)
        self.assertNotEqual(first["carts"], second["carts"])
        stats = stop.pop("shared")
        self.assertEqual(stop, {"cartCount": 10, "quoteCount": 1, "orders": 0})
        self.assertGreater(stats.pop("startup_us"), 0)
        self.assertEqual(
            stats, {"warm_hits": [0] * 4, "final_hits": [3] * 4, "batches": 2}
        )

    def test_one_bad_parent_aborts_the_batch(self):
        for issue in ("hits", "version", "stale"):
            shop = QuoteShop()
            with (
                self.subTest(issue=issue),
                self.pool(shop, fail=issue) as (pool, history),
            ):
                with self.assertRaises(ValueError):
                    drive(shop, pool, base.SET, SHARED, base.STOP)
                self.assertEqual(pool.batches, 0)
            self.assertTrue(all(h[-1] == "close" for h in history))
