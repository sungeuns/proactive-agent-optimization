"""Two local receivers share one durable watch. Reviews do not imply displays."""

import multiprocessing
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.offerwatch_catch_local import handle, view


def receive(path, tick, packet, gate, results):
    gate.wait()
    accepted = handle(path, "sync", tick, packet)
    # Both deliveries commit before either process can consume the review.
    gate.wait()
    results.put((accepted, handle(path, "take", tick)))


class MirrorRace(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.watch = Path(directory.name) / "watch.db"
        self.shop = Path(directory.name) / "shop.db"
        user = {"series": "Store", "sku": "BOOK", "cap": 100000, "until": 7}
        handle(self.watch, "watch", 1, user)
        handle(self.shop, "shop", 1, ("Store", "repeat", {"BOOK": 120000}))
        self.first = handle(self.shop, "update", 2, {"BOOK": 98000})
        self.repair = handle(self.shop, "update", 3, {"BOOK": 99000})

    def race(self, tick, left, right, expected_sync, expected_take):
        ctx = multiprocessing.get_context("spawn")
        gate, results = ctx.Barrier(2, timeout=15), ctx.Queue()
        self.addCleanup(results.close)
        workers = []
        try:
            for packet in (left, right):
                args = self.watch, tick, packet, gate, results
                worker = ctx.Process(target=receive, args=args)
                worker.start()
                workers.append(worker)
            replies = [results.get(timeout=20) for _ in workers]
        finally:
            for worker in workers:
                worker.join(timeout=5)
                if worker.is_alive():
                    worker.kill()
                    worker.join()
        self.assertEqual([w.exitcode for w in workers], [0, 0])
        accepted, taken = zip(*replies)
        self.assertCountEqual(accepted, expected_sync)
        self.assertCountEqual(taken, expected_take)

    def test_two_paths_one_review_even_after_restart_and_repair(self):
        self.race(
            2,
            self.first,
            self.first,
            [view("queued"), view("replay")],
            [view("review", entry=2, total=98000, sku="BOOK", tick=2), view("empty")],
        )
        self.race(
            3,
            self.repair,
            self.repair,
            [view("empty"), view("replay")],
            [view("empty")] * 2,
        )

    def test_recover_current_total_if_both_first_deliveries_were_lost(self):
        self.race(
            3,
            self.repair,
            self.repair,
            [view("queued"), view("replay")],
            [view("review", entry=2, total=99000, sku="BOOK", tick=3), view("empty")],
        )
        self.assertEqual(handle(self.watch, "take", 3), view("empty"))

    def test_late_copy_cannot_overwrite_recovery_or_reopen_withdrawn_watch(self):
        self.assertEqual(handle(self.watch, "sync", 3, self.repair), view("queued"))
        for tick in (2, 3):
            with self.assertRaises(ValueError):
                handle(self.watch, "sync", tick, self.first)
        self.assertEqual(handle(self.watch, "sync", 3, self.repair), view("replay"))
        self.assertEqual(handle(self.watch, "withdraw"), view("withdrawn"))
        self.race(
            3,
            self.first,
            self.repair,
            [view("withdrawn")] * 2,
            [view("withdrawn")] * 2,
        )

    def test_disagreement_before_take_closes_both_paths(self):
        other = self.shop.with_name("other.db")
        handle(other, "shop", 1, ("Store", "repeat", {"BOOK": 120000}))
        different = handle(other, "update", 2, {"BOOK": 97000})
        self.race(
            2,
            self.first,
            different,
            [view("queued"), view("conflict")],
            [view("conflict")] * 2,
        )
        self.assertEqual(handle(self.watch, "sync", 3, self.repair), view("conflict"))
